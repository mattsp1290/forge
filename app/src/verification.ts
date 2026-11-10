import {HttpAgent, type HttpAgentFetchFn} from '@ag-ui/client';
import {z} from 'zod/v4';
import type {ProducerRequest, ProducerManifest} from './verification-producer';

type RequestIdentity = Pick<ProducerRequest, 'request_id' | 'plan_sha256'> & {candidate: Pick<ProducerRequest['candidate'], 'commit'>};
const RequestIdentity = z.object({request_id: z.string(), candidate: z.object({commit: z.string()}), plan_sha256: z.string()}) satisfies z.ZodType<RequestIdentity>;
const ManifestSummary = z.object({outcome: z.enum(['passed', 'failed', 'inconclusive', 'cancelled']), reason: z.enum(['checks_completed', 'required_evidence_missing', 'infrastructure_error', 'worker_lost', 'cancellation_acknowledged', 'termination_unknown'])}) satisfies z.ZodType<Pick<ProducerManifest, 'outcome' | 'reason'>>;

export const VerificationSnapshot = z.object({
  revision: z.number().int().nonnegative(),
  environment: z.object({state: z.string()}),
  recoveries: z.array(z.object({attempt_id: z.string(), target_state: z.string(), original_manifest_sha256: z.string()})),
  requests: z.array(z.object({
    request: RequestIdentity,
    outcome: z.enum(['passed', 'failed', 'inconclusive', 'cancelled']).nullable(),
    sha256: z.string(), phase: z.enum(['queued', 'dispatching', 'terminal']),
    version: z.number().int(), attempt_id: z.string().nullable(),
    cancellation: z.enum(['none', 'requested', 'acknowledged']),
    manifest: ManifestSummary.nullable(),
    error: z.string().nullable(), eligible: z.boolean(), superseded: z.boolean(),
  })),
});
export type VerificationState = {
  snapshot: z.infer<typeof VerificationSnapshot> | null;
  notice: string;
  pending: unknown | null;
};
class VerificationActionError extends Error {
  constructor(readonly status: number) {super(`Verification returned HTTP ${status}`);}
}
export class VerificationClient {
  private value: VerificationState = {snapshot: null, notice: '', pending: null};
  private listeners = new Set<() => void>();
  private generation = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private agent: HttpAgent | null = null;
  private cancellation: {request_id: string; command_id: string; version: number} | null = null;
  constructor(private url: string, private token: string, private conversation: string, private transport: HttpAgentFetchFn) {}
  getSnapshot = () => this.value;
  subscribe = (listener: () => void) => {this.listeners.add(listener); return () => {this.listeners.delete(listener);};};
  private patch(value: Partial<VerificationState>) {this.value = {...this.value, ...value}; this.listeners.forEach(listener => listener());}
  private async command(action: string, data: unknown) {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 40_000);
    try {
    const response = await this.transport(`${this.url}/api/verification/${action}`, {
      method: 'POST', headers: {Authorization: `Bearer ${this.token}`, 'Content-Type': 'application/json'},
      body: JSON.stringify(data), signal: abort.signal,
    });
    const result: unknown = await response.json();
    if (!response.ok) throw new VerificationActionError(response.status);
    return result;
    } finally {clearTimeout(timer);}
  }
  disconnect() {
    this.generation++;
    this.agent?.abortRun();
    this.agent = null;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }
  connect() {
    this.disconnect();
    const generation = this.generation;
    const observe = async () => {
      const agent = new HttpAgent({url: `${this.url}/api/verification/events`, threadId: this.conversation,
        headers: {Authorization: `Bearer ${this.token}`}, fetch: this.transport});
      this.agent = agent;
      agent.subscribe({onEvent: ({event}) => {
        if (generation !== this.generation || event.type !== 'STATE_SNAPSHOT') return;
        const snapshot = VerificationSnapshot.parse(z.object({verification: z.unknown()}).parse(event.snapshot).verification);
        if (snapshot.revision >= (this.value.snapshot?.revision ?? -1)) this.patch({snapshot});
      }});
      try {await agent.runAgent();}
      catch (error) {
        if (generation !== this.generation) return;
        if (error instanceof Error && 'status' in error && [401, 403, 404].some(code => error.status === code)) {
          this.patch({snapshot: null, notice: 'Verification is unavailable for this conversation.'});
          return;
        }
        this.patch({notice: 'Verification observation unavailable. Reconnecting without submitting.'});
      }
      if (generation === this.generation) this.timer = setTimeout(() => {void observe();}, 1000);
    };
    void observe();
  }
  async submit(requestId: string) {
    try {
      let pending = this.value.pending;
      if (!pending) {
        const request = await this.command('template', {conversation_id: this.conversation, request_id: requestId});
        pending = {conversation_id: this.conversation, request};
        this.patch({pending});
      }
      await this.command('admit', pending);
      this.patch({pending: null, notice: 'Verification admitted. Observing the durable queue.'});
    } catch {
      this.patch({notice: 'Verification acknowledgement unavailable. Retry the unchanged request.'});
    }
  }
  async cancel(requestId: string, version: number, commandId: string) {
    const command = this.cancellation ?? {request_id: requestId, version, command_id: commandId};
    this.cancellation = command;
    try {
      await this.command('cancel', {...command, conversation_id: this.conversation});
      this.cancellation = null;
      this.patch({notice: 'Cancellation requested. Stop and cleanup must be confirmed.'});
    } catch (error) {
      const rejected = error instanceof VerificationActionError && error.status < 500;
      if (rejected) this.cancellation = null;
      this.patch({notice: rejected ? 'Cancellation rejected or stale. Refreshing authoritative state.' : 'Cancellation acknowledgement unavailable. Retry the same command.'});
    }
  }
}
