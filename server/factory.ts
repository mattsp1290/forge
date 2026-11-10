import {z} from 'zod/v4';
import {QueueStatus, type FactoryStatus} from '../app/src/factory';

type FactoryConfig = {url: string; verificationUrl?: string; tokens: Record<string, string>};
export type {FactoryStatus};

export async function inspectFactory(config: FactoryConfig): Promise<FactoryStatus> {
  const [runtime, queue] = await Promise.all([
    fetch(config.url + '/health', {redirect: 'error', signal: AbortSignal.timeout(4000)})
      .then(async response => response.ok && z.object({status: z.literal('ready')}).safeParse(await response.json()).success)
      .catch(() => false),
    config.verificationUrl ? inspectQueue(config.verificationUrl, config.tokens.owner) : null,
  ]);
  return {
    checkedAt: new Date().toISOString(), gateway: 'online', runtime: runtime ? 'ready' : 'unavailable',
    verification: queue ? 'installed' : config.verificationUrl ? 'unavailable' : 'unconfigured', queue,
  };
}

async function inspectQueue(url: string, token: string): Promise<FactoryStatus['queue']> {
  try {
    const response = await fetch(url + '/status', {method: 'POST', redirect: 'error', signal: AbortSignal.timeout(5000),
      headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'}, body: '{}'});
    if (!response.ok) return null;
    return QueueStatus.parse(await response.json());
  } catch { return null; }
}
