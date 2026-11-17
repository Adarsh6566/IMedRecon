| # | suite | configuration | executed completely | wall s | headline metrics (A0 = clean, A1 = telephone, A2 = noisy room) |
|---|---|---|---|---|---|
| 1 | i1 | VAD default, prompt catalogue, conditioning off | yes | - | WER 4.3 / 5.7 / 6.9; exact names 87.9 / 86.2 / 78.4; unspoken prompt term in 1 / 1 / 2 of 134 lines; wrong fields 1 / 1 / 2; event F1 0.923 / 0.921 / 0.911; controls with text 0 of 36 |
| 2 | i1 | VAD default, prompt half, conditioning off | yes | - | WER 5.5 / 6.7 / 9.9; exact names 79.3 / 75.0 / 57.8; unspoken prompt term in 3 / 6 / 4 of 134 lines; wrong fields 1 / 1 / 2; event F1 0.903 / 0.897 / 0.867; controls with text 0 of 36 |
| 3 | i1 | VAD default, prompt none, conditioning off | yes | - | WER 12.5 / 13.8 / 18.9; exact names 41.4 / 35.3 / 24.1; unspoken prompt term in 0 / 0 / 0 of 134 lines; wrong fields 1 / 1 / 2; event F1 0.814 / 0.792 / 0.756; controls with text 0 of 36 |
| 4 | i1 | VAD default, prompt percase, conditioning off | yes | - | WER 3.9 / 5.1 / 6.6; exact names 88.8 / 89.7 / 81.9; unspoken prompt term in 0 / 1 / 5 of 134 lines; wrong fields 0 / 1 / 0; event F1 0.926 / 0.925 / 0.917; controls with text 0 of 36 |
| 5 | i1 | VAD default, prompt wrongcase, conditioning off | yes | - | WER 9.3 / 11.2 / 15.6; exact names 50.0 / 48.3 / 37.1; unspoken prompt term in 2 / 1 / 2 of 134 lines; wrong fields 1 / 1 / 1; event F1 0.825 / 0.818 / 0.794; controls with text 0 of 36 |
| 6 | neg | VAD default, prompt catalogue, conditioning off | yes | 3256 | polarity flips on 64 negated sentences A0 0.0% / A2 3.1%; negation word retained 100.0% / 100.0%; status cue recorded by the parser on 56 cue sentences A0 56 / A2 46 |
| 7 | neg | VAD default, prompt none, conditioning off | yes | 2750 | polarity flips on 64 negated sentences A0 0.0% / A2 20.3%; negation word retained 100.0% / 100.0%; status cue recorded by the parser on 56 cue sentences A0 49 / A2 33 |
| 8 | neg | VAD none, prompt none, conditioning previous text | yes | 5257 | polarity flips on 64 negated sentences A0 0.0% / A2 18.8%; negation word retained 100.0% / 100.0%; status cue recorded by the parser on 56 cue sentences A0 47 / A2 30 |
| 9 | lasa | VAD default, prompt catalogue, conditioning off | yes | 426 | spoken look-alike exact A0 68.8% / A2 37.5%; prompt member emitted instead A0 0.0 / A2 0.0; WER 5.8 / 18.3 |
| 10 | lasa | VAD default, prompt lasa, conditioning off | yes | 447 | spoken look-alike exact A0 62.5% / A2 43.8%; prompt member emitted instead A0 0.0 / A2 6.2; WER 5.4 / 14.3 |
| 11 | lasa | VAD default, prompt none, conditioning off | yes | 319 | spoken look-alike exact A0 62.5% / A2 31.2%; prompt member emitted instead A0 0.0 / A2 0.0; WER 14.7 / 29.5 |
| 12 | unseen | VAD default, prompt catalogue, conditioning off | yes | 757 | exact names A0 50.0% / A2 22.5%; WER 9.4 / 16.9; lines with a catalogue term 0.0 / 0.0 |
| 13 | unseen | VAD default, prompt none, conditioning off | yes | 480 | exact names A0 47.5% / A2 7.5%; WER 12.2 / 24.4; lines with a catalogue term 0.0 / 0.0 |
| 14 | vad | VAD default, prompt catalogue, conditioning off | yes | 3674 | no text at all: 0.0% of 480 clips; under half of the words recovered: short 10.8%, sentence 0.4% |
| 15 | vad | VAD none, prompt catalogue, conditioning off | yes | 3677 | no text at all: 0.0% of 480 clips; under half of the words recovered: short 12.1%, sentence 0.8% |
| 16 | vad | VAD sensitive, prompt catalogue, conditioning off | yes | 3679 | no text at all: 0.0% of 480 clips; under half of the words recovered: short 10.8%, sentence 0.4% |
| 17 | nonspeech | VAD default, prompt catalogue, conditioning off | yes | 273 | clips with text 0 of 72; clips emitting a catalogue drug name 0 |
| 18 | nonspeech | VAD none, prompt catalogue, conditioning off | yes | 1351 | clips with text 55 of 72; clips emitting a catalogue drug name 8 |
| 19 | nonspeech | VAD sensitive, prompt catalogue, conditioning off | yes | 273 | clips with text 0 of 72; clips emitting a catalogue drug name 0 |
