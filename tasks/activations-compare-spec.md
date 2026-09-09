# Activations subpage on the model-compare page

Status: SPEC — nothing built yet beyond an offline prototype.

## What this is for

The scoring pipeline now caches model activations in S3 (default-on since
2026-08-12). That makes a class of comparison cheap that was previously
prohibitive: anything requiring two models' responses to the *same* stimuli
used to mean re-running both models.

Measured on the current cache (2 models, 94 shared stimulus sets):

| stimulus set | n | p | model↔model CKA |
| --- | --- | --- | --- |
| hvm-private (MajajHong) | 2560 | 282240 | 0.906 |
| Ferguson2024_color | 48 | 1000 | 0.951 |
| Ferguson2024_convergence | 48 | 1000 | 0.721 |
| Geirhos2021_uniform-noise | 800 | 1000 | 0.821 |
| Geirhos2021_uniform-noise --target8.00--source3.00 | 800 | 1000 | **0.461** |

The last two are the same stimuli and models, differing only by
`place_on_screen` rescaling. Agreement nearly halves. That is a result worth
showing, and it is invisible on a leaderboard.

## Hard constraint: the site never reads the activation cache

Three reasons, all measured rather than assumed:

1. **Size.** Entries reach 5 GB (`hvm-private` is 4.8 GB for two models). Not
   openable in a request cycle, let alone servable.
2. **Impermanence.** The cache is a 365-day rolling window with a 7-day
   noncurrent sweep. Anything the page depends on can expire.
3. **Keying.** Keys carry model- and stimulus-plugin SHAs, so a plugin revision
   silently changes the key. The site would 404 on its own data.

So: a **precompute step** reads the cache and writes small durable artifacts;
the site reads only those. This is the load-bearing decision.

## Artifact tiers

Sizes are measured, for `hvm-private` at n=2560.

| artifact | size | where it lives | who reads it |
| --- | --- | --- | --- |
| centred Gram / RDM | 50 MB | S3, durable prefix | precompute only |
| 2D embedding (n×2 float32) | ~20 KB | S3 | shipped to browser |
| model↔model CKA / RSA scalar | 8 bytes | S3 or DB | shipped to browser |
| RDM thumbnail (PNG) | ~100 KB | S3 | shipped to browser |

The Gram never leaves the server. The browser gets coordinates and scalars.

### Why the Gram is the right intermediate

Linear CKA and RSA depend on the data only through the n×n Gram matrix.
Verified against the full-feature computation on entries where both are
affordable: agreement to **1e-16**, i.e. exact, not approximate.

Compression is `~p/n`, so it is large exactly where cost is:

- `hvm-private`: 4.8 GB → 50 MB (**96.5x**)
- `Ferguson2024_*`: 0.9 MB → 18 KB (49.7x)
- `Geirhos2021_*`: 6.9 MB → 4.9 MB (**1.4x** — p≈n, no win)

This also answers the storage question independently of the website: Grams can
be kept permanently while full activations expire on the 365-day rule.

## Scope

### Buildable now (2 models suffice)
- per-model stimulus geometry: 2D embedding of a model's RDM, rendered with the
  actual stimulus images
- the screening comparison above, as a worked example

### Blocked on coverage (needs many models)
- model↔model similarity matrix. Only 2 models are cached; a 2x2 matrix is not
  a page. It fills automatically as models are scored — build the plumbing, let
  it accumulate.

## Routes

Follows the existing compare pattern (shell renders, JSON fetched after):

```
path(f'{domain}/compare/activations/',      partial(compare_activations.view, domain=domain))
path(f'{domain}/compare/activations/data/', partial(compare_activations.data, domain=domain))
```

## Open questions

1. **Artifact store**: S3 prefix read by the web app, or a DB table? S3 is
   simpler and matches how stimuli are already served; a table gives joins
   against model/benchmark rows.
2. **Who runs precompute**: a Jenkins cron over the cache, or a step appended to
   scoring? Cron decouples it from run success; a scoring step keeps artifacts
   fresh automatically.
3. **Layer matching**. Today's CKA numbers compare whatever layers each cache
   entry happens to hold (`head` for the small sets, mixed for hvm). A defensible
   page needs a stated layer policy — per-region committed layer, or all layers.
4. **Public/private stimuli**. `hvm-private` is private data. Embeddings reveal
   representational geometry and thumbnails reveal the images themselves.
   Private stimulus sets must be excluded from anything browser-facing.

## Checklist

- [x] verify Gram/feature equivalence (1e-16)
- [x] measure compression across a size range
- [x] measure model↔model CKA on a real benchmark (MajajHong 0.906)
- [ ] prototype precompute job writing artifacts to S3
- [ ] inspect artifacts, decide S3-vs-DB
- [ ] settle layer policy
- [ ] confirm private-stimulus exclusion
- [ ] PR: view + route + template
