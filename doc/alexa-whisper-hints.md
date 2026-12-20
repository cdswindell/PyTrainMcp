# Alexa-derived vocabulary hints for local Whisper

Whisper.cpp accepts an `initial_prompt` as decoder context. Our existing local
worker supplies the configured `vocabulary_file` through that mechanism; no model
retraining or extra download is needed. This is a recognition bias, not a rule
that guarantees the audio contains a listed command. See the upstream
[decoder parameters](https://github.com/ggml-org/whisper.cpp/blob/master/include/whisper.h).

The Alexa interaction model supplies useful command words, smoke levels and
switch-position synonyms. Passing all its templates or synonyms is unnecessary;
short focused hints need empirical testing. The [Alexa intent grammar](alexa-compatibility.md)
and this speech hint have different jobs: the grammar interprets a transcript,
while the hint influences which text Whisper produces.

## Experimental candidate

[railway-vocabulary-alexa-candidate.txt](examples/railway-vocabulary-alexa-candidate.txt)
is a fixed candidate, not a new default. It keeps the current Mac railway terms
and adds this short Alexa-derived context:

```text
Smoke is on, off, low, medium, high. Throw switch through or out. Main line or siding.
```

A local Mac small.en/Metal/beam-5 study compared 11 profiles using 24 previously
saved recordings, each replayed three times per profile:

| Measure | Current Mac hint | Candidate |
|---|---:|---:|
| Distinct clips matching on all three replays | 20/24 | 23/24 |
| Smoke clips | 1/2 | 2/2 |
| Switch clips | 1/3 | 3/3 |
| Silence/noise clips remaining blank | 4/4 | 4/4 |
| Median warm transcription request | 0.110s | 0.111s |

Matching ignores case/punctuation and normalizes twelve/12 and thru/through.
The candidate preserved every baseline success in this set. Union Pacific GP35
selection remained a miss. These are tuning results from one speaker, not a
held-out accuracy result or Steam Deck performance measurement. Only high/off
smoke recordings were available; on/low/medium still need fresh microphone tests.
No audio was uploaded and no layout commands were submitted.

Other profiles produced text on noise or extra command words not present in the
audio. Such profiles were rejected. The chosen candidate emitted no text on the
four saved silence/noise clips; this small sample does not prove universal
noise rejection.

## Use and validation

The deployed pilot hint and `roster_vocabulary` setting are unchanged. For a
future diagnostic configuration, copy the candidate to the diagnostic folder
and point `vocabulary_file` in its `voice.json` at that copy. The current worker
loads the file at startup, so a running worker does not reload edits. Keep
`roster_vocabulary` false when reproducing this study; adding roster terms changes
the tested prompt. Existing `read_prompt` validation limits hints to 2048 UTF-8
bytes; Whisper also has its own token context limit.

Use the current source/next pilot with transcript formatting normalization.
The candidate sometimes produces commas or a leading list marker that older
pilots do not consistently route locally. Do not enable a hint by silently
rewriting “sets look high” into a smoke command or guessing a switch position.

Before default adoption, compare the unchanged baseline and this fixed candidate
on fresh, diagnostic-only microphone recordings on both Mac and Steam Deck.
Include all smoke levels, both switch positions and synonyms, names, horn/whistle,
negations, silence and layout noise. Keep those recordings separate from prompt
tuning. Passing this validation should precede any default pilot/Flatpak update.
The existing intent, identity, authorization and backend control checks remain
unchanged. This candidate changes neither the model weights nor audio upload policy.

## Compact railway challenger

[railway-vocabulary-compact-candidate.txt](examples/railway-vocabulary-compact-candidate.txt)
is a second experimental hint for fresh validation, not a replacement default.
On 60 previously observed recordings (56 speech and four silence/noise), a local
small.en/Metal/beam-5 tuning replay matched 47/60 transcripts, compared with 43/60
for the Alexa candidate. Six recordings improved and two regressed; all four
silence/noise recordings stayed blank. Median transcription time was 0.115 seconds.
Engine-88 and horn/whistle errors remained. These counts ignore case/punctuation
and normalize equivalent number spellings; they are tuning results, not unseen
accuracy or Steam Deck timings.

Adding short lists of number words did not reliably fix the recorded number
errors, and some hints caused new output on noise. Keep this challenger frozen
for fresh microphone validation alongside the existing hint. Do not silently
replace the deployed vocabulary file based on these reused recordings.

### Command-correctness replay after parser improvements

A separate inert replay applies one semantic scorer to the original and current
parser: Legacy startup `auto` is equivalent to the expected delayed sequence,
and an omitted horn blast count means one. Tool order, scope/ID, other arguments,
submission status and refusal of negated controls still must match. With this
scorer, all 30 clean expected phrases now pass, compared with 27/30 previously;
the fixes cover digit-by-digit IDs, silent shutdown with a spoken cardinal, and
spoken auxiliary channel/address forms. These are text-parser results.

Using the unchanged recorded transcripts, the current parser correctly handles
20/30 commands from the existing local Alexa hint, 20/30 from OpenAI transcripts,
and 22/30 from the compact challenger. The previous parser scored 19/30, 20/30
and 21/30 respectively under the same semantic scorer. No incorrect-target
submissions were observed in these simulated fixtures. These counts are not
transcript-exact scores, not new audio measurements and not evidence of physical
execution. The 30/30 spoken-command goal is still unmet.

Additional offline gain and silence-padding experiments did not improve total
accuracy without regressions. Natural-sentence hints recovered one horn phrase
but introduced other errors and output on noise. No audio-conditioning or hint
default was changed based on these experiments. Fresh quiet microphone recordings
and the Steam Deck replay remain the next validation steps.
