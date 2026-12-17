# Step: probe the assumed background

Check what the explanation takes for granted before relying on it.

- Ask about each *assumed* term of the ledger that the coming part depends on. Skip *confirmed* terms and terms that will be defined anyway.
- Attach a one-line gloss to each term, so the reader can recognise it under another name and can tell "heard of it" from "can use it".
- Ask at most three or four terms at once. If there are more, the starting point is too far: start earlier.
- Then stop and wait. Do not continue on the hope that the answer is yes.

```
Before I go on, two things I would otherwise take for granted:
1. The pseudo-inverse A^+ of a matrix (the matrix that gives the least-squares solution of Ax = b).
2. The singular value decomposition (writing A as a rotation, a scaling along axes, and another rotation).
Are both familiar, or should I introduce either one first?
```

Reading the answer:

- "Yes" to a term: *confirmed*.
- "Roughly", "I think so", "I've seen it": *new*. Give a two-sentence refresher at first use.
- "No": *new*. It gets its own short arc before the main explanation resumes.
- No answer to one of the terms: still *assumed*; define it at first use.

When the reader cannot be asked (written material, slides), the probe becomes a prerequisites line at the top, written as things the reader can test themselves on ("you can solve a linear system by elimination"), not as course names.
