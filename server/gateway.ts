import {workspaceAction, type Workspace} from './workspace';
import { createHash, timingSafeEqual } from 'node:crypto';
import { createServer, type IncomingMessage, type RequestListener } from 'node:http';
import { Readable } from 'node:stream';
import { readFile, realpath } from 'node:fs/promises';
import { resolve, extname, sep } from 'node:path';
import { RunAgentInputSchema } from '@ag-ui/core/schemas';
import { z } from 'zod/v4';
import { Snapshot, Decision, Prompt } from '../app/src/contract';
import type { ListenerPolicy, ProxySettings } from './access';

export const GatewayConfig = z.object({
  url: z.string().url().refine(value => {
    const url = new URL(value);
    return url.protocol === 'http:' && url.hostname === '127.0.0.1';
  }),
  verificationUrl: z.string().url().refine(value => new URL(value).hostname === '127.0.0.1' && new URL(value).protocol === 'http:').optional(),
  tokens: z.record(z.string(), z.string().min(32)),
});

async function body(request: IncomingMessage) {
  let size = 0;
  const chunks: Buffer[] = [];
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 64_000) throw new Error('body_too_large');
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8')) as unknown;
}

export function gatewayHandler(config: z.infer<typeof GatewayConfig>, policy: ListenerPolicy, webRoot?: string, services?: Workspace): RequestListener {
  const external = policy.kind === 'privateProxy' ? new URL(policy.settings.origin) : null;
  const hashes = Object.entries(config.tokens).map(([principal, token]) => ({
    principal, token, hash: createHash('sha256').update(token).digest(),
  }));
  return async (request, response) => {
    response.setHeader('Cache-Control', 'no-store');
    response.setHeader('X-Content-Type-Options', 'nosniff');
    const send = (status: number, code: string) => {
      response.writeHead(status, {'Content-Type': 'application/json'});
      response.end(JSON.stringify({code}));
    };
    if (policy.kind === 'privateProxy') {
      const source = request.socket.remoteAddress?.replace(/^::ffff:/, '') ?? '';
      if (source !== '127.0.0.1') return send(403, 'proxy_source_rejected');
      if (request.headers.host !== external?.host) return send(403, 'host_rejected');
    } else if (!/^127\.0\.0\.1(?::[0-9]+)?$/.test(request.headers.host ?? '')) {
      return send(403, 'host_rejected');
    }
    if (!request.url?.startsWith('/') || request.url.startsWith('//')) return send(400, 'invalid_path');
    const url = new URL(request.url ?? '/', 'http://127.0.0.1');
    if (!url.pathname.startsWith('/api/')) {
      if (!webRoot || request.method !== 'GET') return send(404, 'not_found');
      const root = resolve(webRoot);
      let pathname: string;
      try { pathname = decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname); }
      catch { return send(400, 'invalid_path'); }
      const path = resolve(root, '.' + pathname);
      if (!path.startsWith(root + sep)) return send(404, 'not_found');
      const asset = path.slice(root.length);
      const mime: Record<string, string> = {'.js': 'text/javascript', '.ttf': 'font/ttf', '.css': 'text/css',
        '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.woff2': 'font/woff2'};
      const contentType = asset === '/index.html' ? 'text/html' :
        asset === '/metadata.json' ? 'application/json' :
        asset.startsWith('/_expo/static/') || asset.startsWith('/assets/') ? mime[extname(path)] : undefined;
      if (!contentType) return send(404, 'not_found');
      try {
        const file = await realpath(path);
        if (!file.startsWith(await realpath(root) + sep)) return send(404, 'not_found');
        const content = await readFile(file);
        response.setHeader('Content-Type', contentType);
        response.end(content);
      } catch { send(404, 'not_found'); }
      return;
    }
    const authorization = request.headers.authorization ?? '';
    const digest = createHash('sha256').update(authorization.slice(7)).digest();
    const credential = authorization.startsWith('Bearer ') && hashes.find(entry => timingSafeEqual(entry.hash, digest));
    if (!credential) return send(401, 'authentication_required');
    const allowedOrigin = external?.origin ?? `http://${request.headers.host}`;
    if (request.headers.origin !== undefined && request.headers.origin !== allowedOrigin) {
      return send(403, 'origin_rejected');
    }
    if (/^\/api\/(?:session|catalog|factory|secrets|chats(?:\/.*)?)$/.test(url.pathname)) {
      if (url.search) return send(404, 'not_found');
      if (credential.principal !== 'owner') return send(403, 'workspace_owner_required');
      const result = await workspaceAction(services, url.pathname, request.method, request, body);
      response.writeHead(result.status, {'Content-Type': 'application/json'});
      response.end(JSON.stringify(result.data));
      return;
    }
    const verification = /^\/api\/verification\/(template|admit|cancel|snapshot|events)$/.exec(url.pathname);
    if (verification) {
      if (!config.verificationUrl) return send(404, 'verification_not_installed');
      if (request.method !== 'POST' || url.search) return send(405, 'method_not_allowed');
      try {
        const payload = await body(request);
        const action = verification[1];
        let forwarded = payload;
        if (action === 'events') {
          const observation = RunAgentInputSchema.parse(payload);
          if (observation.messages.length || observation.tools.length || observation.context.length || Object.keys(observation.state ?? {}).length || Object.keys(observation.forwardedProps ?? {}).length) return send(400, 'observation_only');
          forwarded = {conversation_id: observation.threadId};
        }
        const upstream = await fetch(config.verificationUrl + '/' + (action === 'events' ? 'snapshot' : action), {
          method: 'POST', redirect: 'manual',
          headers: {Authorization: `Bearer ${credential.token}`, 'Content-Type': 'application/json'},
          body: JSON.stringify(forwarded), signal: AbortSignal.timeout(40_000),
        });
        const result: unknown = await upstream.json();
        if (action === 'events' && upstream.ok) {
          const observation = RunAgentInputSchema.parse(payload);
          response.writeHead(200, {'Content-Type': 'text/event-stream'});
          for (const event of [
            {type: 'RUN_STARTED', threadId: observation.threadId, runId: observation.runId},
            {type: 'STATE_SNAPSHOT', snapshot: {verification: result}},
            {type: 'RUN_FINISHED', threadId: observation.threadId, runId: observation.runId},
          ]) response.write(`data: ${JSON.stringify(event)}\n\n`);
          response.end();
        } else {
          response.writeHead(upstream.status, {'Content-Type': 'application/json'});
          response.end(JSON.stringify(result));
        }
      } catch {
        send(503, 'acknowledgement_unknown_retry_same_request');
      }
      return;
    }
    const match = /^\/api\/conversations(?:\/([0-9a-f-]{36})(?:\/(inputs|decision|events|cancel))?)?$/.exec(url.pathname);
    if (!match || url.search) return send(404, 'not_found');
    const [, cid, action] = match;
    if (cid && !z.string().uuid().safeParse(cid).success) return send(400, 'invalid_conversation');
    const method = request.method;
    if (method !== (cid && !action ? 'GET' : 'POST')) return send(405, 'method_not_allowed');
    let payload: unknown;
    try {
      if (method === 'POST') {
        const input = await body(request);
        if (!cid) payload = z.object({id: z.string().uuid()}).strict().parse(input);
        else if (action === 'inputs') payload = Prompt.parse(input);
        else if (action === 'decision') payload = Decision.parse(input);
        else if (action === 'cancel') payload = z.object({}).strict().parse(input);
        else {
          const observation = RunAgentInputSchema.parse(input);
          if (observation.threadId !== cid || observation.messages.length || observation.tools.length || observation.context.length || Object.keys(observation.state ?? {}).length || Object.keys(observation.forwardedProps ?? {}).length) return send(400, 'observation_only');
          payload = observation;
        }
      }
    } catch { return send(400, 'invalid_command'); }
    const path = '/conversations' + (cid ? `/${cid}` : '') + (action ? `/${action === 'decision' ? 'human' : action}` : '');
    const abort = new AbortController();
    response.on('close', () => abort.abort());
    try {
      const upstream = await fetch(config.url + path, {
        method, redirect: 'manual', headers: {Authorization: `Bearer ${credential.token}`, 'Content-Type': 'application/json'},
        body: method === 'POST' ? JSON.stringify(payload) : undefined, signal: abort.signal,
      });
      if (upstream.ok && (!action || !cid)) {
        const snapshot = Snapshot.parse(await upstream.json());
        response.writeHead(upstream.status, {'Content-Type': 'application/json'});
        response.end(JSON.stringify(snapshot));
        return;
      }
      response.writeHead(upstream.status, {
        'Content-Type': upstream.headers.get('content-type') ?? 'application/json',
        ...(action === 'events' ? {'X-Accel-Buffering': 'no'} : {}),
      });
      if (upstream.body) {
        const reader = upstream.body.getReader();
        const stream = Readable.from((async function* () {
          try {
            while (true) {
              const next = await reader.read();
              if (next.done) return;
              yield next.value;
            }
          } finally { reader.releaseLock(); }
        })());
        stream.on('error', () => response.end());
        stream.pipe(response);
      }
      else response.end();
    } catch {
      if (!response.headersSent) send(503, 'acknowledgement_unknown_retry_same_request');
      else response.end();
    }
  };
}

export function gateway(config: z.infer<typeof GatewayConfig>, webRoot?: string, services?: Workspace) {
  return createServer(gatewayHandler(config, {kind: 'loopback'}, webRoot, services));
}

export function privateGateway(config: z.infer<typeof GatewayConfig>, settings: ProxySettings, webRoot?: string, services?: Workspace) {
  const server = createServer(gatewayHandler(config, {kind: 'privateProxy', settings}, webRoot, services));
  server.on('connection', socket => {
    const source = socket.remoteAddress?.replace(/^::ffff:/, '') ?? '';
    if (source !== '127.0.0.1') socket.destroy();
  });
  server.keepAliveTimeout = 120_000;
  server.headersTimeout = 125_000;
  return server;
}
