# Animation recipe: a visual for every list item

When a list builds item by item, each item should bring its own small animation (`.items .item` + `.item-viz`), started when the item comes in (`if (step >= k && prev < k)`).

Examples (hook `cpc2` in the SSL example deck):
- "Bigger encoders" → a stack of layers that grows, with a pulse running through it.
- "Layer norm instead of batch norm" → a patches × features grid; BN highlights a column across all patches, LN one row.

Starter: `items` in `<skill-dir>/assets/deck-template/slides.js`.
