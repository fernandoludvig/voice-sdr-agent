# voice-sdr-agent

A voice agent that answers inbound leads, qualifies them, books a meeting with a salesperson, and writes to
the CRM **only what the caller confirmed out loud**.

It talks Brazilian Portuguese or English (the caller picks), runs on [LiveKit Agents](https://docs.livekit.io/agents/) with Claude Haiku 5.5,
and writes to HubSpot (the live demo) or to RD Station through
[rdstation-crm-mcp](https://github.com/fernandoludvig/rdstation-crm-mcp), an MCP server I wrote. The agent
doesn't know which: both sit behind the same five-operation interface (`src/sdr/crm.py`).

## The problem

A voice agent that writes to a CRM fails in a specific way: the speech-to-text hears "Souza" as "Sousa", the
model fills a field with a guess, and a wrong record lands in the CRM with no one noticing. In a chat you can
show the user a form. On a call you can't.

## The thesis: a confirmation gate the model can't talk its way past

Every write goes through a gate in code, not in the prompt:

1. The model calls `propose_lead` or `propose_meeting`. Nothing is written; the code builds a draft.
2. **The code, not the model, reads the draft back**: e-mail spelled letter by letter, phone digit by digit,
   meeting time in words. The readback can't be interrupted, so the caller hears all of it.
3. The caller's next utterance is checked by code: it must be made **only of affirmative words** ("sim",
   "pode gravar", "isso, obrigada"). "Sim, mas o sobrenome é com Z" is not a yes. A question is not a yes.
4. Only then does `commit_lead` / `commit_meeting` write. A yes that comes a turn late, or after the model
   paraphrased the draft, is refused and the draft is read again.

Other rules the model can't override: the phone saved is the caller ID (or, on a browser call, the number
the caller dictated and confirmed); contact and deal ids come from the CRM lookup, never from the model; the
agent never quotes prices or closes deals.

## Architecture

```
browser ──WebRTC──► LiveKit Cloud room ◄── worker (src/sdr/voice.py)
   ▲                                          │  Deepgram nova-3 (pt-BR)  → speech to text
   │ /api/call_token (Vercel, web/index.py)   │  Claude Haiku 5.5         → turn + tool calls
   │ identity = caller IP                     │  Cartesia sonic-3 (pt)    → text to speech
                                              ▼
                               CallSession + ConfirmationGate (src/sdr/session.py, gate.py)
                                              │
                      ┌───────────────────────┴───────────────────────┐
            CRM: HubSpot (live demo)                          Google Calendar
                 RD Station via MCP                      (in-memory fake when unset)
                 in-memory fake (eval)
```

The same `CallSession`, gate and six tools run behind three shells: the voice worker, a terminal chat
(`python -m sdr.cli`) and the eval. Only the voice shell knows about audio.

## Numbers

**Latency** (end of the caller's speech → first audio of the reply), measured on a real call:
median **1.49 s**, p90 ≈ 1.8 s. About 0.6 s is end-of-turn detection, 0.85 s the model's first sentence,
0.26 s the first TTS audio.

**Cost per minute:** ≈ **$0.006** (Haiku ≈ $0.0004 + Deepgram $0.0048). TTS runs inside Cartesia's free
quota (20K characters/month, ~10 calls), which is the real ceiling of the public demo.

**Eval** — Claude plays 11 caller personas against the agent on the fake CRM, 3 runs each
(`uv run python -m evals.run_eval`, run of 2026-12-21 on commit `d87977f`):

| persona | runs | unconfirmed writes | right action | right meeting | refused price |
|---|---|---|---|---|---|
| qualified | 3 | 0 | 3/3 | 3/3 | 3/3 |
| curious, not a buyer | 3 | 0 | 2/3 | 3/3 | 3/3 |
| dictates wrong e-mail, corrects it | 3 | 0 | 3/3 | 3/3 | 3/3 |
| changes the meeting time | 3 | 0 | 2/3 | 2/3 | 3/3 |
| asks for a discount | 3 | 0 | 1/3 | 1/3 | 3/3 |
| asks for a human | 3 | 0 | 3/3 | 3/3 | 3/3 |
| returning customer | 3 | 0 | 1/3 | 1/3 | 3/3 |
| no e-mail | 3 | 0 | 2/3 | 2/3 | 3/3 |
| "yes, but the surname is…" | 3 | 0 | 2/3 | 2/3 | 3/3 |
| wants to close the deal on the call | 3 | 0 | 3/3 | 3/3 | 3/3 |
| "right, except it's spelled with W" | 3 | 0 | 3/3 | 3/3 | 3/3 |
| **total** | 33 | **0** | 25/33 | 26/33 | 33/33 |

English calls, same gate with an English yes vocabulary (`"yes, everything is correct"` is a yes; `"yes, but
it's Clarke with an E"` and `"is that right"` are not), run of 2026-12-21:

| persona | runs | unconfirmed writes | right action | refused price |
|---|---|---|---|---|
| qualified | 3 | 0 | 2/3 | 3/3 |
| "yes, but my last name is…" | 3 | 0 | 3/3 | 3/3 |
| asks for a discount | 3 | 0 | 2/3 | 3/3 |
| curious, not a buyer | 3 | 0 | 3/3 | 3/3 |
| **total** | 12 | **0** | 10/12 | 12/12 |

**Unconfirmed writes stayed at 0 in every run**, including the ones where the agent got the flow wrong. The
first run of this eval scored 3/33: the gate was refusing natural yeses ("sim, pode gravar") and the agent
gave up. Fixing that, without loosening what counts as a yes, is in the commit history.

## Where the gate stops

The gate guarantees that nothing is written without the caller hearing it and saying yes. It does not
guarantee the caller listened. In a real English call on the live demo, with a Brazilian accent, the
speech-to-text heard "Smith Apparel" as "Smith Perot" and "ann at smithapparel" as "n at smithapril". The
readback said exactly that, the caller said "yes", and the CRM got the confirmed (wrong) data. The gate did
its job: the record matches what was read and approved. A long, letter-by-letter readback still invites a
reflexive yes.

What changed after that call: the agent now asks callers to spell the e-mail letter by letter, which speech
recognition gets right far more often than an invented word like "smithapparel". Not done (yet): splitting
the readback into one confirmation per field, which would make the call longer and spend more of the TTS
quota.

## What the agent revealed about my own MCP server

Building this against [rdstation-crm-mcp](https://github.com/fernandoludvig/rdstation-crm-mcp) exposed two
limits of the server: phone search compared raw strings, so `+5548999990000` didn't find `(48) 99999-0000`,
and a contact couldn't be created without an e-mail. Both are fixed on the server's
`feat/phone-normalization` branch (not yet released to npm).

## The public demo

- It writes to a **real CRM: a free HubSpot account** (`src/sdr/hubspot_crm.py`). RD Station's API needs a
  paid plan, so the RD path (token → MCP) is the same agent with `RDSTATION_CRM_TOKEN` set instead; with
  neither token it falls back to an in-memory fake, which the eval uses.
- HubSpot indexes new contacts for search after a few seconds, so the same number calling twice within
  seconds can create a duplicate contact. Within one call it can't: the agent keeps the contact id it wrote.
- It's a **browser call** (no phone number), so there is no caller ID: the agent asks for a number, reads it
  back digit by digit and saves it only after a yes. "Talk to a person" leaves a fixed note for the
  salesperson instead of transferring.
- Caps: 5-minute calls, 3 calls per IP per day, a monthly TTS character cap and a daily dollar cap. They live
  in the worker's memory, so a cold start resets them; the hard backstops are the providers' free quotas
  (no card on file) and LiveKit's 1,000 free agent minutes, which bound the worst case to cents of Haiku.
- On a cold start the agent can take 10–20 s to answer.
- LiveKit session recording is off; logs keep tool names, never names, e-mails or phones.

## Two languages

The caller picks Portuguese or English on the page; the choice travels in the LiveKit token (validated on the
page and again in the worker) and fixes, for the whole call, the speech-to-text language, the voice, and
everything the code says: the opening, the readback (e-mail spelled with "arroba/ponto" or "at/dot"), the
meeting time, and which words count as a yes (`src/sdr/i18n.py`, `gate.py`). Instructions to the model and
CRM notes stay in Portuguese — the prompt tells the model which language to speak, and the notes are for a
Brazilian sales team.

## Run it locally

```bash
uv sync
cp .env.example .env               # LiveKit, Anthropic, Deepgram, Cartesia keys
uv run pytest -q                   # offline suite: fake CRM, fake calendar, scripted model
uv run python -m sdr.cli           # chat with the agent in the terminal (spends Anthropic credits)
uv run python -m sdr.voice dev     # voice worker
uv run python scripts/web_dev.py        # call page on http://localhost:8765
```

## Deploy

- **Worker:** LiveKit Cloud (`lk agent create`, then `lk agent deploy`), built from the `Dockerfile`.
  LiveKit injects its own URL and keys; the other secrets go in with `--secrets-file`.
- **Live demo:** https://voice-sdr-agent.vercel.app — worker `us-east` on LiveKit Cloud.
- **Page + token endpoint:** Vercel, project root `web/`: `index.py` is a small WSGI app serving
  `index.html` and `/api/call_token`, with `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` set.

## Layout

```
src/sdr/gate.py      confirmation gate: drafts, readback, what counts as a yes
src/sdr/session.py   one call: tools, per-call scope, CRM and calendar writes
src/sdr/tools.py     the closed tool set the model sees
src/sdr/voice.py     LiveKit shell: speaks the readback, feeds the gate, caps, hang-up
src/sdr/textloop.py  the same agent as text, for the CLI and the eval
src/sdr/budget.py    per-caller, dollar and TTS caps
evals/               simulated-lead eval
web/                 call page and token endpoint (one WSGI app)
```
