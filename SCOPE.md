# What belongs in the database

The database grows from the survey *XRAI for Intelligent and Sustainable AEC*
([Naikade et al., 2026](https://doi.org/10.5281/zenodo.20283895)) and keeps its scope. These
rules restate the survey's inclusion and exclusion criteria (Appendix A.6) so that people and
AI agents apply them the same way.

## The test

A paper belongs here when **all three** hold:

1. **Buildings and spaces.** Its subject is the built environment at building, room or site
   scale: design, construction, operation, renovation, heritage, end of life, valuation, or how
   people use and experience buildings.
2. **XR or AI.** It applies, builds or evaluates extended reality (VR, AR, MR) or artificial
   intelligence (computer vision, 3D reconstruction, generative models, LLMs/VLMs,
   reinforcement learning, machine learning).
3. **Substance.** It is peer-reviewed, a preprint with clear impact (widely cited, accepted at a
   top venue, or with released code or data), or an authoritative report, standard or industry
   case study that the field relies on.

It must also fit at least one of the fifteen sub-themes in
[`src/taxonomy.py`](src/taxonomy.py) (`python xrai.py taxonomy`). If you cannot name one, it
probably does not belong.

Foundational methods without a buildings focus (NeRF, 3D Gaussian Splatting, DUSt3R, ScanNet++)
are in scope **when the field builds on them directly** for reality capture or scene
understanding. Say so in the pull request.

## Out of scope

Following the survey, leave out work that is **only** about:

1. Robotics or automation unrelated to spatial intelligence, such as generic construction
   robotics or additive manufacturing.
2. Urban-scale simulation or GIS city models, unless directly integrated with XR or BIM.
3. Traditional visualisation without AI.
4. Purely theoretical AI or HCI work with no architectural or spatial context.

Also leave out general machine-learning references (textbooks, LSTM, YOLO, diffusion models in
general), even though the survey cites some for background; marketing pages with no technical
or evaluative content; and duplicates. Check with `python xrai.py check-duplicate <doi|arXiv
id|title>` first.

## Borderline cases

When unsure, open the pull request anyway and explain your reasoning in its description. The
maintainer decides. A clear "this is borderline because ..." is more useful than a confident
guess.
