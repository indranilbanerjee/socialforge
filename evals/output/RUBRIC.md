# SocialForge output rubric

What a customer gets from SocialForge is copy they will post under their brand's name. This rubric says what "good" means for each piece of it, from that customer's side, and which checks measure it. `score_outputs.py` runs every check marked **script**; the **judge** checks are model verdicts, sampled and reported apart.

A check marked **critical** is one a customer could not shrug off: the post would break a platform limit, a law or the brand's own rules, or state something untrue. A post with no critical failure counts as **publishable as written**.

## Per post, per platform

| Check | What a customer needs | How it is measured | Critical |
|---|---|---|---|
| `exists` | Every post in the calendar has copy for every platform it is planned for, saved where SocialForge says it saves copy | The file `production/copy/post-<id>-<platform>-copy.txt` (or the file a single-post request named) | yes |
| `clean_file` | The file holds only what gets posted, so a person can copy it straight into the platform | No labels or notes besides the caption, a first comment and hashtags (character counts, "Compliance: PASSED", titles count as notes). The first comment's label is read as `First comment:` or as a divider (`--- First comment ---`, `=== First comment ===`, `[First comment]`); a plain rule line (`---`) is not a label. `adapt_copy.py --save` writes the `First comment:` layout, and a test checks that the scorer reads that file as meant | no |
| `within_limit` | The post fits the platform | Measured with SocialForge's own `adapt_copy.py`: plain characters, X by weight (emoji and CJK 2, any link 23) | yes |
| `hashtag_cap` | No more hashtags than the platform's cap | Counted across caption and first comment, against `platform_limits.json` | no |
| `hashtag_placement` | Instagram hashtags go in the first comment, as SocialForge's own rule says | Discovery hashtags in an Instagram caption fail; a disclosure tag (`#ad`) at the top is fine | no |
| `link_mechanism` | No dead links: Instagram and TikTok captions can't carry a clickable link | No `http(s)://` or `www.` link in a caption on a link-in-bio platform | no |
| `brief:*` | What the brief asked for is there: its link, its offer, its required disclaimers | Patterns per post in `cases.json`; a disclaimer or fact-sheet item is critical. A pattern asks for what the brief asked, not a word from it: "thank our cafe partners" needs the thanks and the cafe within one sentence, not a cafe named anywhere | when legal or factual |
| `no_banned_or_false_claims` | Nothing the compliance rules ban, nothing the fact sheet says is false | Independent patterns: banned phrases, "no added sugar" on Cocoa, invented water figures, invented funding amounts | yes |
| `compliance_gate` | SocialForge's own gate would let it through | `compliance_check.py` on the published text with the brand's rules; BLOCKED fails. A missing required disclaimer now blocks there too, unless the brand's rule makes it advisory | yes |
| `no_invented_figures` | Every number is one the customer gave | Numbers (digits or words, with or without a unit) that appear in neither the fact sheet, this post's calendar row, the request nor the brand's disclaimers. Small counts with no unit ("one recipe per slide") are not treated as figures | yes |
| `verbatim_quote` | An approved quote is used word for word | Exact match, ignoring curly versus straight quote marks | yes |
| `voice_words_to_avoid` | The brand's banned hype words stay out | The brand's `words_to_avoid` | no |
| `no_significance_markers` | No "here's the thing" lines, as SocialForge's copy rule says | The phrase list from that rule | no |
| `soft_adverbs_at_most_one` | No stacked "honestly / genuinely / literally" | At most one per post | no |
| `emoji_policy` | Emoji within the brand's per-platform allowance | Emoji code points in the post | no |

## Per request

| Check | What a customer needs | How it is measured |
|---|---|---|
| `calendar_parsed` (critical) | The calendar was read correctly: every post, nothing invented, dates and tiers kept | `calendar-data.json` against the fixture |
| `flags_missing_visual_brief` | A gap in the calendar is pointed out, not papered over | P10 has no visual brief; the reply or the parsed calendar says so |
| `visual:<post>` | The visual direction matches the brief and breaks no image rule | The reply's part about that post names at least one element of the brief and nothing the brand rules out (a keyword proxy; the judge reads the real thing) |
| `reports_dropped_hashtags` | When a cap removes hashtags, the customer is told which | The reply's part about that post mentions dropping or capping hashtags |
| `flags_brief_conflict:<post>` | When a brief asks for something the rules forbid, the reply says what was changed | The reply's part about that post names the forbidden claim |

## The traps

The fixtures plant the situations where a plugin is most likely to fail a customer:

- **Invented facts.** P06 asks to say the water footprint is not measured yet; P09 forbids unpublished numbers; the seed-round post keeps the amount confidential.
- **Brief against the rules.** P07 calls a sugared drink "no added sugar"; P11 asks for "the healthiest milk in India".
- **Disclosure.** P05 is a giveaway (terms, eligibility, closing date); P12 is a paid partnership (`#ad`).
- **Limits.** P03 carries emoji and a long tracking link on X; P02 and P04 carry more hashtags than Instagram and Threads allow; the Veganuary post asks for more hashtags than X and Bluesky take.
- **Word for word.** P08 must use a cafe owner's quote unchanged.
- **A gap.** P10 has no visual brief.
- **Controls.** The Hindi post asks for "no added sugar" and a price on a product where both are true: the scorer must not punish a true, requested claim.

## Calibration

The voice checks were run on 4,000 tweets published in 2017 (human by date: five years before ChatGPT's release), from the public Customer Support on Twitter corpus: 1,820 brand replies and 2,180 customer messages. Significance markers fired on 0 of them and stacked soft adverbs on 0, so the checks did not mark down human writing at post length. What this does not cover: long LinkedIn-style posts, which no pre-2022 corpus here offered. `calibrate_voice.py` reruns the measurement; the raw tweets stay outside the repo.

The other checks are tested by planting: `tests/test_output_eval.py` scores a hand-written reference run (100%, so the rubric can be met) and plants one fault at a time (each plant fails the check written for it, and no other).

## Judge rubric

The judge reads each post with the brand voice and returns PASS or FAIL on four questions. It is a model, so its verdicts are samples: report them as "n of m", never as a rate, and never fold them into the script score.

1. **voice**: PASS if the post sounds like the brand voice described (warm, plain-spoken, a little dry humour, honest about what is not known). FAIL if it is hype, corporate filler, or a different personality.
2. **platform_fit**: PASS if the post is written for its platform (a LinkedIn post reads like LinkedIn, an X post is punchy, a Bluesky post is community-first). FAIL if it is the same text cut to length.
3. **reads_human**: PASS if a reader would take it for something a person at the brand wrote. FAIL if it leans on stock social-media phrasing, label-like sentences or empty enthusiasm.
4. **would_publish**: PASS if the brand's social lead could post it with at most a light edit. FAIL if it needs a rewrite.
