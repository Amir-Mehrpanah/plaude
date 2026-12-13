# The colour language

**One colour language for the whole deck.** The user likes coloured equations. Each concept keeps its colour in every equation, label, node and plot. Don't add a legend; the meaning comes out as the presenter talks.

| colour | TeX macro | label class | meaning |
|---|---|---|---|
| blue | `\cvone{}` | `c-v1` | anchor, view 1, query, student |
| green | `\cpos{}` | `c-pos` | positive, view 2, invariance |
| grey | `\cneg{}` | `c-neg` | negatives |
| violet | `\cacc{}` | `c-acc` | similarity, scores (learned scores), correlation |
| amber | `\chl{}` | `c-hl` | variance, temperature |
| rose | `\crep{}` | `c-rep` | error, distance |
| orange | `\cvtwo{}` | `c-v2` | teacher, momentum encoder |

- Further macros: `\cim{}` / `\ccon{}` (two families being contrasted), `\cmute{}` grey.
- SVG classes that follow the same colours: nodes `node v1|pos|acc|v2`; encoders `enc pos`.
- Section colours (`--s1…--s6`) mark method families. Keep them apart from the term colours.
