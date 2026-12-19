# Suggestions for arkitekt

These are bugs newswitch ran into in arkitekt's own packages and works around for now. Each one
says what goes wrong, how to see it, a fix to make in arkitekt, and where newswitch works around
it. Once arkitekt has the fix, remove the workaround.

Found with arkitekt-fastapi 4.2.0 (arkitekt 19.9.0, arkitekt-runtime 11.4.0), while getting
newswitch's CI to pass on Linux, macOS and Windows (December 2026).

## arkitekt-fastapi

### 1. `AsyncAgentTestClient` drops websocket messages that arrive slowly

**Where:** `arkitekt_fastapi/testing.py`, `AsyncAgentTestClient._ws_listener` (around line 662).

**What goes wrong:** the listener waits for each message like this:

```python
data = await asyncio.wait_for(
    loop.run_in_executor(None, receive_sync), timeout=0.1
)
```

After 0.1 s, `wait_for` stops waiting, but the thread running `receive_sync` is still blocked in
`receive_text()`. The next message goes to that thread, whose result nobody reads, so the message
is lost. The next loop starts another thread that waits for the message after it. Any message
more than 0.1 s after the one before it can be lost this way.

**What it does to tests:** on slow CI runners (Windows, macOS), a task's `YIELD`, which carries its
result, got lost while its `COMPLETED` arrived. Tests then failed with "returned nothing" or
`StopIteration` at random. A standalone reproduction (same pattern, 3 messages 0.25 s apart)
receives 0 of 3.

**Fix:** keep the receive that is still pending instead of giving it up, and wait on it again:

```python
pending = None
while not self._stop_ws.is_set():
    if pending is None:
        pending = loop.run_in_executor(None, receive_sync)
    done, _ = await asyncio.wait({pending}, timeout=0.1)
    if not done:
        continue
    data, pending = pending.result(), None
    if data is None:
        break
    ...
```

Another way is to have one thread for the whole session put every message into an
`asyncio.Queue` with `loop.call_soon_threadsafe`.

**newswitch's workaround:** `backend/tests/conftest.py`, `_listen_losing_nothing`, which an
autouse fixture (`agent_test_client_losing_nothing`) patches in as the listener.

### 2. `/states/{interface}` answers 500 in the moment a state is being published

**Where:** `arkitekt_fastapi/detail_routes/states.py` (`current_state`, around line 404) and
`arkitekt_fastapi/agent.py`, `aget_revised_state` (around line 1008).

**What goes wrong:** the route checks `interface not in agent.states` and answers a 404, "State not
initialized". There is a moment after a state is in `agent.states` but before
`_current_shrunk_states` has it. In that moment `aget_revised_state` raises
`AgentException("No shrunk state found for interface ...")`, and the request fails with a 500
instead of a 404. In the async test client, the exception reaches the test.

This shows up because `AsyncAgentTestClient.__aenter__` returns as soon as the transport is
connected, while startup hooks, which publish the states, may still be running. A test that reads
a state first thing sometimes gets the 404 (handled) and sometimes the exception (not handled).
macOS runners hit it.

**Fix:**
- Decide whether the state is there from the same place it is served from: check
  `_current_shrunk_states`, or have `aget_revised_state` return None and answer that with the
  404. Then a client gets "not yet" or the state, never a 500.
- Optionally, let `AsyncAgentTestClient.__aenter__` also wait for the startup hooks to finish
  (or for every registered state to be initialized), so a test can read a state as soon as it is
  inside the `async with`.

**newswitch's workaround:** `backend/tests/conftest.py`, `state_of(client, name)`, which keeps
asking until the state is served, and treats both the 404 and the `AgentException` as "not yet".
