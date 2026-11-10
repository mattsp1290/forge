import React, {useEffect, useState, useSyncExternalStore} from 'react';
import {AccessibilityInfo, AppState, Platform, Text, View} from 'react-native';
import {randomUUID} from 'expo-crypto';
import {ConversationClient} from './controller';
import {transport} from './transport';
import {Action, Body, Card, Field, Heading, useUI, type Session} from './ui';
import type {Choice} from './contract';

const row = {flexDirection: 'row', flexWrap: 'wrap', gap: 8} as const;

function Goal({client, leave}: {client: ConversationClient; leave: () => void}) {
  const state = useSyncExternalStore(client.subscribe, client.getSnapshot);
  const verification = useSyncExternalStore(client.verification.subscribe, client.verification.getSnapshot);
  const {colors} = useUI();
  const [inbox, setInbox] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  useEffect(() => {
    const online = () => {void client.connect();};
    const offline = () => client.disconnect();
    const subscription = AppState.addEventListener('change', phase => phase === 'active' ? online() : offline());
    if (Platform.OS === 'web') {
      globalThis.addEventListener('online', online);
      globalThis.addEventListener('offline', offline);
    }
    return () => {
      subscription.remove();
      if (Platform.OS === 'web') {
        globalThis.removeEventListener('online', online);
        globalThis.removeEventListener('offline', offline);
      }
      client.disconnect();
    };
  }, [client]);
  useEffect(() => {
    if (Platform.OS === 'ios' && state.notice) AccessibilityInfo.announceForAccessibility(state.notice);
  }, [state.notice]);
  const act = async (operation: () => Promise<void>) => {
    setBusy(true);
    try {await operation();} catch { /* The controller publishes the action outcome. */ }
    finally {setBusy(false);}
  };
  const snapshot = state.conversation;
  const request = snapshot?.human;
  const terminal = snapshot?.phase === 'cancelled' || snapshot?.phase === 'failed';
  function decide(choice: Choice) {
    if (request) void act(() => client.resolve({request_id: request.id, version: request.version, choice}));
  }
  return <>
    <Card>
      <Heading>Conversation identity</Heading>
      <Text selectable testID="conversation-id" style={{color: colors.text}}>{client.id}</Text>
      <Text testID="connection" style={{color: colors.muted}}>{state.connection} · {snapshot?.phase ?? 'loading'} · revision {snapshot?.revision ?? 0}</Text>
      <View style={row}>
        <Action label="Conversation" secondary selected={!inbox} onPress={() => setInbox(false)} />
        <Action label={`Inbox (${request ? 1 : 0})`} secondary selected={inbox} onPress={() => setInbox(true)} />
      </View>
      {!inbox && snapshot && <View style={{gap: 5}}>
        <Body muted>Fixture context · {snapshot.context.project} · {snapshot.context.notes.map(note => note.key).join(', ')}</Body>
        {snapshot.inputs.map(input => <Body key={input.request_id}>Goal · {input.outcome} · {input.text}</Body>)}
      </View>}
      {!inbox && state.messages.map(message => <View key={message.id}>
        <Body style={{fontWeight: '700'}}>{message.role}</Body>
        <Body>{message.role === 'tool' ? 'Fixture step completed.' : 'content' in message && typeof message.content === 'string' ? message.content : 'Coworker activity'}</Body>
        {'toolCalls' in message && message.toolCalls?.map(tool => <Body muted key={tool.id}>
          {tool.function.name === 'choose_next_step' ? 'Waiting for your next step' : 'Recording a synthetic work item'}
        </Body>)}
      </View>)}
      {request ? <View testID="decision-card" style={{gap: 10}}>
        <Heading>What should the coworker do next?</Heading>
        <Body muted>Request {request.id} · version {request.version}</Body>
        <View style={row}>
          <Action label="Inspect fixture" disabled={busy || terminal} onPress={() => decide('inspect')} />
          <Action label="Test fixture" disabled={busy || terminal} onPress={() => decide('test')} />
        </View>
      </View> : <Body>{snapshot?.decisions.length ? `Decision recorded · ${snapshot.decisions.at(-1)?.resolution}` : 'No pending input.'}</Body>}
      {!inbox && <>
        <Field label="Goal" value={state.pendingPrompt?.text ?? text} onChangeText={setText} multiline editable={!state.pendingPrompt && !busy && !terminal} />
        <Action label={state.pendingPrompt ? 'Retry same goal' : 'Send goal'} disabled={busy || terminal || !snapshot || (!state.pendingPrompt && (!text.trim() || snapshot.inputs.length >= 4 || snapshot.phase !== 'idle'))}
          onPress={() => void act(async () => {
            await client.submit(state.pendingPrompt ?? {request_id: randomUUID(), text}); setText('');
          })} />
        <Body muted>{snapshot?.inputs.length ?? 0} of 4 goal inputs used.</Body>
      </>}
      <Text accessibilityLiveRegion="polite" style={{color: colors.text}}>{state.notice}</Text>
      <View style={row}>
        <Action secondary label="Reconnect" onPress={() => void client.connect()} />
        <Action secondary label="Disconnect" onPress={() => client.disconnect()} />
        <Action secondary label="Close goal" onPress={leave} />
        {!terminal && <Action secondary label={confirmCancel ? 'Confirm cancel conversation' : 'Cancel conversation'} disabled={busy}
          onPress={() => confirmCancel ? void act(() => client.cancel()) : setConfirmCancel(true)} />}
      </View>
    </Card>
    {verification.snapshot && <View testID="verification-queue"><Card>
      <Heading>Verification queue</Heading>
      <Text testID="verification-environment" style={{color: colors.text}}>Environment · {verification.snapshot.environment.state}</Text>
      {verification.snapshot.requests.map(run => <View key={run.request.request_id} style={{gap: 5}}>
        <Body>Request {run.request.request_id}</Body>
        <Body>{run.phase} · {run.superseded ? 'superseded' : run.outcome ?? 'waiting for result'}</Body>
        <Body muted>Candidate {run.request.candidate.commit}</Body>
        <Body muted>Attempt {run.attempt_id ?? 'not acquired'}</Body>
        <Body muted>Evidence eligible · {run.eligible ? 'yes' : 'no'} · Cancellation {run.cancellation}</Body>
        {run.error && <Body>Execution uncertain. Target reconciliation required.</Body>}
        {run.phase !== 'terminal' && <Action label={`Cancel verification ${run.request.request_id}`} disabled={busy}
          onPress={() => void act(() => client.verification.cancel(run.request.request_id, run.version, randomUUID()))} />}
      </View>)}
      {verification.snapshot.recoveries.map(item => <Body key={item.attempt_id}>Recovery · {item.attempt_id} · {item.target_state}</Body>)}
      <Action label={verification.pending ? 'Retry same verification' : 'Verify installed candidate'} disabled={busy}
        onPress={() => void act(() => client.verification.submit(randomUUID()))} />
      <Body muted>{verification.notice}</Body>
    </Card></View>}
  </>;
}

export function GoalWorkflows({session, queueId}: {session: Session; queueId?: string}) {
  const [id, setId] = useState('');
  const [pending, setPending] = useState('');
  const [client, setClient] = useState<ConversationClient | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const live = React.useRef(true);
  useEffect(() => {live.current = true; return () => {live.current = false;};}, []);
  async function open(create: boolean, selectedId?: string) {
    setBusy(true); setError('');
    const cid = create ? pending || randomUUID() : selectedId ?? id.trim();
    if (create) {setPending(cid); setId(cid);}
    const next = new ConversationClient(session.endpoint, session.token, cid, transport);
    try {
      if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(cid)) throw new Error();
      if (create) await next.create();
      else {await next.refresh(); await next.connect();}
      if (!live.current) {next.disconnect(); return;}
      setClient(next); setPending('');
    } catch {next.disconnect(); setError('Could not open this goal. Check the conversation identity and runtime status.');}
    finally {setBusy(false);}
  }
  if (client) return <Goal client={client} leave={() => setClient(null)} />;
  return <Card>
    <Heading>Goal workflows</Heading>
    <Body muted>Start a durable fixture goal or open an existing decision inbox by its conversation identity.</Body>
    <View style={row}>
      <Action secondary label={pending ? 'Retry new conversation' : 'New conversation'} disabled={busy} onPress={() => void open(true)} />
      {queueId && <Action secondary label="Open verification queue" disabled={busy} onPress={() => void open(false, queueId)} />}
    </View>
    <Field label="Conversation identity" value={id} onChangeText={setId} />
    <Action secondary label="Continue conversation" disabled={!id.trim() || busy} onPress={() => void open(false)} />
    {error && <Body>{error}</Body>}
  </Card>;
}
