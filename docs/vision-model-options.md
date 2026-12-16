# A vision model that grades like CGC: prior work and options

Status: brainstorm, December 2026. Nothing here is built yet; the data loop it depends on is (see [grading-loop.md](grading-loop.md)).

## What we're building, in one paragraph

ComicGrade AI identifies a comic from photos of its front, back and spine, estimates its grade on the 10-point scale with a per-area breakdown (corners, spine, edges, surface, color, centering), values it, and says whether professional grading would pay off. Today a general-purpose vision model (Claude) does the scan. The goal is a model **trained on real CGC outcomes**, so that it grades the way CGC's graders do, with the grading loop measuring how close it gets.

## What already exists (December 2026 search)

**No published model or dataset grades comic condition.** Searches of arXiv and the web found comic *content* research (panels, characters, speech balloons, cover recognition) but nothing on physical condition. There is no model to download and fine-tune; we would be among the first to train one on real outcomes.

**Comic apps doing AI grading today:**

| Who | What they say | Evidence |
|---|---|---|
| [ComicMintAI](https://www.comicmintai.com/ai-comic-book-grader/) | Photo upload → CGC-style grade band, confidence, value, submit-or-skip verdict | Says itself it publishes no accuracy figure ([homepage](https://www.comicmintai.com/)); notes CGC uses human graders, no AI ([comparison](https://www.comicmintai.com/cgc-vs-cbcs-vs-ai-grading/)) |
| [TroCuri](https://trocuri.com/grading/comics/) | AI reads covers against the CGC scale; a person approves each grade | Positions itself as not a replacement for CGC |
| [Nyckel](https://www.nyckel.com/pretrained-classifiers/comic-book-grade/) | Pretrained classifier with 10 coarse labels (Mint … Poor) | No accuracy published; far coarser than the 0.5–10 scale |

None publishes measured agreement with CGC. **That is our opening:** a grade that states its measured accuracy against real CGC results would stand out.

**Trading cards are ahead, and the methods transfer:**

- **PSA** bought the AI company **Genamint** in 2021 to fingerprint cards, detect alterations and assist graders; humans still grade ([announcement](https://prnewswire.com/news-releases/professional-sports-authenticator-acquires-genamint-to-introduce-next-generation-technology-to-grading-process-301273225.html)).
- **TAG Grading** grades with machine-learning image capture that finds defects, which human experts review before the grade is final ([TAG](https://help.taggrading.com/en/articles/6747668-is-tag-grading-ai)).
- **Research:** corner grading with transfer learning (VGG, InceptionV3) and a 2024 *Computers in Industry* paper using DenseNet with **confidence calibration**, scoring each corner as none / minor / medium / major defect ([LJMU](https://researchonline.ljmu.ac.uk/id/eprint/25294/)). A 2025 preprint grades all criteria with **YOLOv8 defect detection** plus image processing, and notes that whole-image CNNs are accurate but can't show *where* the defect is ([Research Square](https://www.researchsquare.com/article/rs-8098898/latest)). A [Roboflow prototype](https://roboflow.com/blog/using-computer-vision-to-make-card-grading-faster-and-cheaper) uses alignment checks plus a YOLO detector for edge wear, corner wear, centering and surface damage. A patent ([US 12,106,334](https://patentsgazette.uspto.gov/week40/OG/html/1527-1/US12106334-20241001.html)) feeds measured features into a model trained on averaged sub-grades.

**The pattern everyone converges on:** find and measure defects per area → score each area → combine into the overall grade, with humans reviewing. That is also how CGC grades: the grade is driven by the worst significant defects, area by area. It's the design to copy.

## Recommended design: grade the way a CGC grader works

```
photos / video sweep
   │
   ├─► 1. Capture check (on phone): blur, glare, crop, tilt; flatten the cover
   │
   ├─► 2. Identify: cover matching + text/barcode reading → top 3 → user confirms
   │
   └─► 3. Grade
         a. Locate the book's areas: spine, 4 corners, edges, surface
         b. Find defects in each area (detector on high-resolution crops)
         c. Score each area's severity (none / minor / medium / major), calibrated
         d. Combine into the grade (ordinal model trained on real CGC outcomes)
         e. Report a range sized so the real grade lands inside as often as claimed
```

### Candidate models for each job

| Job | Candidates | Notes |
|---|---|---|
| Capture check | Small on-device classifier; classic image measures for blur and glare | Cheap; improves everything downstream |
| Cover matching | Image embeddings: **CLIP**, **SigLIP** or **DINOv2** | Milestone 1 showed CLIP separates the two Action #1000 covers, with thin margins |
| Text and barcode | On-device text recognition plus barcode reading | Modern barcodes' extra digits often encode issue, cover and printing |
| Defect detection | **YOLO**-family, **RT-DETR** or **Mask R-CNN** on corner/spine/edge crops | Same choice as the card research. **Check licences**: some popular YOLO releases are AGPL, which affects a closed commercial app |
| Surface scuffs and stains | Anomaly detection (for example the open-source **anomalib** library) | Learns "clean cover" and flags what differs; needs few labels |
| Defect markup | **SAM** (Segment Anything) to outline defects; Claude to draft labels; a person checks | Cuts labeling time |
| Area severity | Per-area classifiers with calibration, as in the corner-grading paper | Directly mirrors how graders deduct |
| Final grade | Ordinal regression; gradient-boosted trees on defect features as a first, explainable version | Respects that 9.4 sits between 9.2 and 9.6 |
| Honest ranges | Conformal prediction | Makes "likely 9.0 to 9.4" statistically true |

## Training it to grade like CGC

1. **Labels come from CGC itself:** raw photos taken *before* submission, paired with the grade that comes back. The grading loop collects exactly this. **CGC grader's notes**, a paid option on submissions, list the defects a grader saw. They are the best possible defect-level labels, so ask users who buy them to record them.
2. **Fastest seed: a data partner.** A shop or dealer who photographs books just before submitting them could produce hundreds of labeled books in weeks.
3. **Licensed slab photos, with care.** The grade is printed on the slab label, so a model can learn to read the label instead of the book. Labels must be masked. Photos through plastic also differ from raw phone photos.
4. **Balance the grades.** Most submitted books are 9.0+, so lower grades need extra weight, or the model always guesses high.
5. **Measure every step against held-out CGC results** with the existing accuracy gate. Promote a model only at **80% within ±0.5** on books it never trained on, and only if it beats the current one.

## Limits to state honestly

Page quality, interior damage, restoration and pressing need the book in hand. Every comparable product keeps a human in the loop or calls its output an estimate. We should too: "estimated on the 10-point scale, not affiliated with CGC."

## Decisions to make

1. **Which era first?** Modern books (barcodes, mostly high grades) are easier. Golden and Silver Age books are where grading judgment, and money, matter most.
2. **Data partner?** Who could photograph books before submission?
3. **Grader's notes:** encourage users to buy them on submissions we track?
4. **Budget:** labeling time, GPU training and per-scan serving.
5. **Native app timing:** on-device capture and matching need the App Store app (and the Expo upgrade).

## Sources

- ComicMintAI: [grader](https://www.comicmintai.com/ai-comic-book-grader/), [homepage](https://www.comicmintai.com/), [CGC vs AI](https://www.comicmintai.com/cgc-vs-cbcs-vs-ai-grading/)
- [TroCuri comic grading](https://trocuri.com/grading/comics/)
- [Nyckel comic book grade classifier](https://www.nyckel.com/pretrained-classifiers/comic-book-grade/)
- [PSA acquires Genamint (PR Newswire)](https://prnewswire.com/news-releases/professional-sports-authenticator-acquires-genamint-to-introduce-next-generation-technology-to-grading-process-301273225.html)
- [TAG Grading: is TAG AI?](https://help.taggrading.com/en/articles/6747668-is-tag-grading-ai)
- [Automated corner grading of trading cards (LJMU)](https://researchonline.ljmu.ac.uk/id/eprint/25294/)
- [TCG-AI preprint (Research Square)](https://www.researchsquare.com/article/rs-8098898/latest)
- [Roboflow: computer vision for card grading](https://roboflow.com/blog/using-computer-vision-to-make-card-grading-faster-and-cheaper)
- [US Patent 12,106,334](https://patentsgazette.uspto.gov/week40/OG/html/1527-1/US12106334-20241001.html)
