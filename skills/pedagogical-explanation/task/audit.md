# Term audit: find what the audience has not been given

Input: a draft and its audience, with whatever is confirmed about them. Output: a numbered issue list and the term ledger. Never a rewrite.

Go through the draft in the order the audience meets it. At the first occurrence of every technical term, symbol, acronym and named method, including those inside equations, figures and axis labels, decide:

- *confirmed* for this audience: pass;
- defined at or before this point, in a place the audience sees: pass;
- otherwise: an issue.

Further issues:

- a definition that itself uses an undefined term;
- two names for one object;
- a term defined once and reused after a gap long enough to forget it, with no reminder;
- more than two new terms introduced in one unit (paragraph, slide);
- a step skipped that the audience cannot supply ("it follows that" over a gap);
- an explanation whose order breaks the arc (definition before any motivation, no example).

Output, in order of appearance:

```
1. <location: slide 4 / para 2>, "<term>": <used before definition | never defined | defined via undefined "<other>" | alias of "<name>" | reused after gap>. Status: <assumed | new>.
   Fix: <where the definition goes> - "<one-line definition using only confirmed or already-defined terms>".
```

- Give a direction and the one-line definition; the author applies it.
- Close with the ledger and one line of totals: terms, issues, new terms per unit at the worst unit.
- If nothing needs changing, say so in one line. Do not invent issues.

Run the audit with fresh eyes. With a fresh agent, give it only the draft and the audience. Without one, do it as a separate labelled pass: re-read the draft alone, in audience order, with the topic knowledge set aside. Whatever needed that knowledge to be understood is an issue.
