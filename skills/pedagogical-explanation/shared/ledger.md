# The term ledger

Before writing or auditing, list every concept, symbol, acronym, technique and named result the explanation relies on, other than the target itself. Include what appears inside equations, figures and axis labels. Give each entry a status:

| Status | Meaning |
|---|---|
| confirmed | the reader stated or demonstrated it in this conversation, or the user confirmed it for the audience |
| assumed | plausible from the reader's background, not confirmed |
| new | the reader does not have it |

Rules:

- No term is used before it is *confirmed* or defined.
- An *assumed* term is resolved before use: by asking the reader, by asking the user about the audience, or by defining it anyway. Never by hoping.
- A *new* term is defined at first use, with its own short example when it is not trivial.
- A term needed only to define another term is also an entry. Follow the chain down until every entry rests on *confirmed* terms.
- More than a few *new* terms means the starting point is too far from the reader. Start earlier, or route around the term with something confirmed.
- Evidence updates the ledger. A wrong or hesitant answer to a check moves a term back to *new*.

Keep the ledger as a table for the whole task and report it when asked:

```
term | status | first use | defined at
pseudo-inverse | assumed | para 3 | -
SVD | new | para 3 | para 2 (to add)
```
