---
title: Noise Ceiling Corrections to Neural Benchmarks
date: 2026-12-19
author: Brain-Score Team
category: Research
tags: benchmarks, noise ceiling, scoring, versions
excerpt: Why several benchmark versions changed in 2026 and scores moved: a noise ceiling must be on the same scale as the score it normalizes.
featured: false
show_on_site: true
---

# Noise Ceiling Corrections to Neural Benchmarks

In 2026 we corrected how several neural benchmarks normalize a model's score by the noise ceiling. This post records what changed and why scores moved.

## Why

A noise ceiling from split-half reliability must be on the same scale as the score it normalizes: the reliability itself for explained variance (r²), and its square root for a correlation (r). This point is explained in van Bree S, Styrnal M, Hebart MN (2026), ["How much variance does your model explain? A clarifying note on the use of split-half reliability for computing noise ceilings"](https://doi.org/10.1371/journal.pcbi.1014999), PLoS Comput Biol 22(12): e1014999.

## January 2026

Neural scores were normalized as (r / ceiling)²; we corrected this to r² / ceiling (vision pull requests [#2169](https://github.com/brain-score/vision/pull/2169) and [#2244](https://github.com/brain-score/vision/pull/2244)). We did not announce this change at the time. The following benchmarks got a new version, and all models were scored again:

- From 2026-01-15: `FreemanZiemba2013.V1-pls` and `FreemanZiemba2013.V2-pls` (version 3); `MajajHong2015.V4-pls` and `MajajHong2015.IT-pls` (version 4); `Sanghavi2020`, `SanghaviJozwik2020` and `SanghaviMurty2020`, each `V4-pls` and `IT-pls` (version 2).
- From late February 2026: `Gifford2022.IT-ridgecv`, `Hebart2023_fmri.{V1,V2,V4,IT}-ridgecv` and `Papale2025.{V1,V4,IT}-ridgecv` (version 3).

## December 2026

A community report (vision issue [#2765](https://github.com/brain-score/vision/issues/2765), pull request [#2766](https://github.com/brain-score/vision/pull/2766)) led to version 2 of two benchmark families:

- `Zerbe2026_fmri.{V1,V2,V4,IT}-{tau,ood}-ridgecv` (LAION-fMRI): the explained-variance score was divided by the square root of the noise ceiling; it is now divided by the noise ceiling. Scores increase by a factor of about 1.2 to 1.3. The model order within each benchmark changes very little (rank correlation between old and new scores of 0.975 to 0.998 per benchmark).
- `Maniquet2024-confusion_similarity`: the correlation score was divided by the split-half correlation; it is now divided by its square root (ceiling 0.535 to 0.833). Scores decrease; before, some models reached the clip at 1.

For these benchmarks, model scores were recalculated from the stored per-model results with the corrected ceiling; models were not run again.

## What you see on the leaderboard

The [leaderboard](/vision/leaderboard/) shows the latest version of each benchmark. The past-date view keeps the earlier values.

We thank the authors of the paper for their clear note, and the community member whose report led to the December correction.
