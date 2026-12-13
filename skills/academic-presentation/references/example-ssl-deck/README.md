# Example deck: self-supervised representation learning

A 39-slide, 30-minute reading-group talk (survey §1 intro, §7 taxonomy, §3 information maximization, §5 contrastive
methods) built with this engine and revised through many rounds of feedback. It is the reference for tone, density,
colour language, pacing (`data-auto` on every built slide) and animation. `deck.js`/`deck.css`/`snap.js`/`voice.js`
are the template's; `assets/images.js` (the puffin photo from the survey, plus Lab and Sobel views) is not included.

Slide id → what it demonstrates (hooks in `slides-*.js`, markup in `index.html`):

| id | pattern |
|---|---|
| `title`, `div-*`, `end` | canvas backdrops (`cluster`, `whiten`, `contrast`, `drift`) |
| `agenda` | outline rows, right-aligned descriptions |
| `rep` | particles flowing image → encoder → vector, most discarded; kept/discarded chips |
| `ssl` | supervised vs self-supervised lanes; rotating image with its generated label |
| `anatomy` | twin pipeline built stage by stage; last build dims training-only parts |
| `sim` | unit circle with live cosine / normalized squared error read-outs |
| `tax-tree` | taxonomy tree with draw-on edges, cross-membership, "today" vs "next talk" boxes |
| `tax-fam` | five cards with mini mechanisms; dimmed + tagged on the last build |
| `timeline` | dots appearing chronologically, focus build |
| `invariance` | views re-augmenting and their embeddings pulled together |
| `collapse` | healthy / complete / dimensional collapse with live covariance and log-det |
| `transforms` | live augmentations of one image (noise on canvas, blur, jitter, crop, flip, Sobel) |
| `barlow` | live cross-correlation matrix annealing to identity, loss meters |
| `vicreg` | three cards: variance hinge, invariance springs, covariance decorrelating |
| `wmse` | centre → whiten → pull positives with real whitening; no-whitening inset collapses |
| `im-sum` | three mini matrices in a summary |
| `pullpush` | anchor/positive/negatives on a circle with force arrows |
| `infonce` | candidate line-up: similarity, NCE and InfoNCE columns over "training" |
| `ratio` | densities, density ratio, mutual-information bound bars |
| `cpc` | image split into patches, context scan with prediction arrows, positives/negatives |
| `cpc2` | a mini animation for each list item |
| `cmc` | Lab views, view-specific encoders, cross-view InfoNCE on a circle, stale memory bank |
| `simclr` | batch → views → points on a circle with real InfoNCE gradient descent → live similarity matrix |
| `negsrc` | bubble chart: number vs consistency of negatives |
| `moco` | student/teacher with EMA track, FIFO queue of keys |
| `ccons` | false negative pushed away; plain list of drawbacks |
| `bridge` | ZᵀZ vs ZZᵀ with sweeping highlights |
| `mi` | InfoNCE bound vs batch size, all curves in at once |
| `temp` | temperature slider driving softmax weights and push arrows; equation under the slider |
| `ctable` | comparison table of the contrastive methods |
| `takeaways` | summary |
| `history` | ImageNet linear probe (top-1 dot, top-5 ring) and COCO mask AP over time: a cursor sweeps 2018→2022 once, results land as it passes, best-so-far line; methods not in the talk grey |
| `end` | textless finale (WebGL, `data-bleed`): a point sculpture whose two shadows are the puffin and a speech bubble with a question mark; Platonic solids orbit in the taxonomy colours; light shafts in haze; touch ripples, drag turns, click collapses |
