# Example deck: one slide per paper (pitches)

Eleven slides pitching ten papers to a reading group so people can choose what to present: a title whose point cloud
sorts into one cluster per paper, one slide per paper, and an overview where puffins (one colour per presenter) are
assigned to papers at random when the presenter says "I'm feeling lucky" (`DECK_PHRASES` → `deck:lucky`).

Each paper slide has the same skeleton (`.slide.pitch`): title, authors · venue line, a figure that animates the
paper's core mechanism (left, ~1000×570), and three blocks on the right — Contribution, Why read it, Result (one big
number with its benchmark, checked against the paper) — then the reference with its DOI. Details go to the notes.

| id | figure |
|---|---|
| `title` | Gaussian cloud sorting into ten clusters coloured by family |
| `dino` | crops; teacher logits minus a running centre, sharpened; the student's distribution moves towards it |
| `simclr` | six images, two random views each, live InfoNCE gradient descent on a circle; the drawn augmentations are named |
| `mae` | 75 % of 8×8 patches masked, visible patches fly into the encoder, decoder fills in with mask tokens |
| `lejepa` | SIGReg computed live: random directions, Epps–Pulley statistic against N(0,1), points step to an isotropic Gaussian from bad starts |
| `ident` | after the paper's Fig. 1: latents moving under stationary Gaussian motion, observed through a spiral, recovered up to rotation; build: Hermite spectrum |
| `latent` | a random hierarchy grown depth by depth, latent vs token prediction arcs, the paper's sample-complexity scalings |
| `cleandift` | frozen U-Net on the noisy image (teacher), trainable copy on the clean one (student), timestep head; build: student alone at inference |
| `recon` | PCA of the puffin's patches: top vs bottom components; reconstruction gains detail one component at a time |
| `lewm` | Push-T: encoder, action-conditioned predictor, squared error + SIGReg; build: CEM planning in latent space |
| `duality` | K, KᵀK and KKᵀ computed live; gradient descent on the contrastive then the non-contrastive loss, equal Frobenius norms |
| `overview` | ten cards with tiny loops; puffins on a wire walk to their papers on "I'm feeling lucky" |

`window.PRESENTERS` in `index.html` lists names and dates; `window.DECK_SECTIONS` overrides the sections.
