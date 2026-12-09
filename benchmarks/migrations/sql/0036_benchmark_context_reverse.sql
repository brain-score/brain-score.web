-- Generated from benchmarks/sql/mv.sql: the views that depend on mv_final_benchmark_context.

DROP MATERIALIZED VIEW IF EXISTS mv_final_benchmark_context CASCADE;
CREATE MATERIALIZED VIEW mv_final_benchmark_context AS
SELECT
  -- Benchmark type: our text-based primary key from BenchmarkType
  t.identifier AS benchmark_type_id,
  -- For leaf nodes, use the latest instance version; for abstract/dummy nodes, version is 0.
  CASE
    WHEN ls.is_leaf THEN COALESCE(li.latest_version, 0)
    ELSE 0
  END AS version,
  -- For leaves, take the ceiling from the instance; if missing, default to 'X'
  COALESCE(bi.ceiling::text, 'X') AS ceiling,
  bi.ceiling_error,
  bi.meta_id,
  -- Aggregate the immediate children from our benchmark children view.
  bc.children,
  -- Build the parent JSON object using the parent identifier from BenchmarkType.
  (
    SELECT row_to_json(p)
    FROM (
      SELECT pbt.identifier,
             pbt.domain,
             pbt.reference_id,
             pbt."order",
             pbt.parent_id,
             pbt.visible,
             pbt.owner_id
      FROM brainscore_benchmarktype pbt
      WHERE pbt.identifier = t.parent_id
    ) p
  ) AS parent,
  -- Use the propagated root_parent value.
  t.visible,
  t.owner_id,
  t.root_parent,
  t.depth,
  -- Include the domain column from mv_benchmark_tree
  t.domain AS domain,
  -- Include the benchmark's own reference_id
  t.reference_id AS benchmark_reference_id,
  -- Include the benchmark's reference information
  br.author AS benchmark_author,
  br.year AS benchmark_year,
  br.url AS benchmark_url,
  (br.author || ' et al., ' || br.year) AS benchmark_reference_identifier,
  br.bibtex AS benchmark_bibtex,
  -- Count descendant leaves: count leaves in the subtree (using the sort_path) minus one if current is a leaf.
  (
    SELECT COUNT(*)
    FROM mv_leaf_status ls2
    JOIN mv_benchmark_tree t2 ON ls2.benchmark_identifier = t2.identifier
    WHERE ls2.is_leaf
      AND ls2.sort_path LIKE t.sort_path || '%'
      AND t2.visible=True
  ) - (CASE WHEN ls.is_leaf THEN 1 ELSE 0 END) AS number_of_all_children,
  -- Overall order is computed using a row_number ordered by the DFS sort_path.
  ROW_NUMBER() OVER (ORDER BY t.sort_path) - 1 AS overall_order,
  -- Build a versioned benchmark identifier (concatenating the identifier and version)
  t.identifier || '_v' || CASE
                             WHEN ls.is_leaf THEN COALESCE(li.latest_version, 0)
                             ELSE 0
                           END AS identifier,
  -- Compute short_name by stripping off the lab prefix (everything before the first dot; assumes lab prefix does not contain capital letters)
  -- A simpler approach was used by postgresql was running into issue with incorrect regex escaping
  CASE
      WHEN position('.' in t.identifier) > 0
           AND substring(t.identifier FROM 1 FOR position('.' in t.identifier) - 1) ~ '[A-Z]'
      THEN
          t.identifier
      WHEN position('.' in t.identifier) > 0 THEN
          substring(t.identifier FROM position('.' in t.identifier) + 1)
      ELSE
          t.identifier
  END AS short_name,
  bi.id AS benchmark_id,
-- JSONB columns for data_meta, metric_meta, stimuli_meta
jsonb_build_object(
    'benchmark_type', bdm.benchmark_type,
    'task', bdm.task,
    'region', bdm.region,
    'hemisphere', bdm.hemisphere,
    'num_recording_sites', bdm.num_recording_sites,
    'duration_ms', bdm.duration_ms,
    'species', bdm.species,
    'datatype', bdm.datatype,
    'num_subjects', bdm.num_subjects,
    'pre_processing', bdm.pre_processing,
    'brainscore_link', bdm.brainscore_link,
    'data_publicly_available', bdm.data_publicly_available,
    'extra_notes', bdm.extra_notes
  ) AS benchmark_data_meta,
  jsonb_build_object(
    'type', bmm.type,
    'reference', bmm.reference,
    'public', bmm.public,
    'brainscore_link', bmm.brainscore_link,
    'extra_notes', bmm.extra_notes
  ) AS benchmark_metric_meta,
  jsonb_build_object(
    'num_stimuli', bsm.num_stimuli,
    'datatype', bsm.datatype,
    'stimuli_subtype', bsm.stimuli_subtype,
    'total_size_mb', bsm.total_size_mb,
    'brainscore_link', bsm.brainscore_link,
    'extra_notes', bsm.extra_notes
  ) AS benchmark_stimuli_meta
FROM mv_benchmark_tree t
JOIN mv_leaf_status ls ON t.identifier = ls.benchmark_identifier
LEFT JOIN mv_latest_benchmark_instance li
  ON t.identifier = li.benchmark_type_id AND ls.is_leaf
LEFT JOIN brainscore_benchmarkinstance bi
  ON bi.benchmark_type_id = t.identifier
     AND bi.version = CASE
                        WHEN ls.is_leaf THEN COALESCE(li.latest_version, 0)
                        ELSE 0
                      END
LEFT JOIN mv_benchmark_children bc
  ON t.identifier = bc.parent_id
LEFT JOIN brainscore_reference br
  ON t.reference_id = br.id
LEFT JOIN brainscore_benchmark_data_meta bdm
  ON bdm.id = bi.data_meta_id
LEFT JOIN brainscore_benchmark_metric_meta bmm
  ON bmm.id = bi.metric_meta_id
LEFT JOIN brainscore_benchmark_stimuli_meta bsm
  ON bsm.id = bi.stimuli_meta_id;

DROP MATERIALIZED VIEW IF EXISTS mv_base_scores CASCADE;
CREATE MATERIALIZED VIEW mv_base_scores AS
WITH s_ranked AS (
  SELECT
    s.*,
    ROW_NUMBER() OVER (
      PARTITION BY s.model_id, s.benchmark_id
      ORDER BY
        (s.score_raw IS NOT NULL) DESC,  -- prioritize non-null score_raw
        s.score_raw DESC NULLS LAST      -- highest score_raw if both non-null
    ) AS rn
  FROM brainscore_score s
)
SELECT
  s.id,
  m.model_id,
  fbc.benchmark_type_id,
  fbc.benchmark_id,
  fbc.version,
  fbc.overall_order,
  s.score_raw,
  -- Cap score_ceiled between 0 and 1 inclusive
  CASE
    WHEN s.score_ceiled IS NULL THEN NULL
    WHEN s.score_ceiled::text ILIKE 'nan' THEN s.score_ceiled
    ELSE GREATEST(LEAST(s.score_ceiled::numeric, 1), 0)
  END AS score_ceiled,
  s.error,
  s.comment,
  s.start_timestamp,
  s.end_timestamp,
  CASE WHEN s.score_raw IS NOT NULL THEN TRUE ELSE FALSE END AS is_complete
FROM
  -- All models
  (SELECT DISTINCT model_id FROM mv_model_data) m
CROSS JOIN
  -- All leaf benchmarks with valid benchmark_id (instances)
  (
    SELECT
      benchmark_id,
      benchmark_type_id,
      version,
      overall_order
    FROM mv_final_benchmark_context
    WHERE benchmark_id IS NOT NULL
      AND benchmark_type_id IN (
        SELECT benchmark_identifier
        FROM mv_leaf_status
        WHERE is_leaf = TRUE
      )
  ) fbc
LEFT JOIN s_ranked s
  ON s.model_id = m.model_id
  AND s.benchmark_id = fbc.benchmark_id
  AND s.rn = 1;

DROP MATERIALIZED VIEW IF EXISTS mv_base_scores_fixed_engineering CASCADE;
CREATE MATERIALIZED VIEW mv_base_scores_fixed_engineering AS
SELECT
  bs.id,
  bs.model_id,
  bs.benchmark_type_id,
  bs.benchmark_id,
  bs.version,
  bs.overall_order,
  bs.score_raw::float8,
  CASE
    WHEN bs.comment ILIKE '%error%' AND bs.score_ceiled IS NULL THEN 'NaN'::float8
    WHEN fbt.root_parent ILIKE '%engineering%' THEN bs.score_raw::float8
    ELSE bs.score_ceiled::float8
  END AS score_ceiled,
  bs.error,
  bs.comment,
  bs.start_timestamp,
  bs.end_timestamp,
  bs.is_complete
FROM mv_base_scores bs
JOIN mv_final_benchmark_context fbt
  ON bs.benchmark_type_id = fbt.benchmark_type_id;

DROP MATERIALIZED VIEW IF EXISTS mv_model_scores CASCADE;
CREATE MATERIALIZED VIEW mv_model_scores AS
SELECT
  fbc.benchmark_id,
  fbc.identifier AS benchmark_id_version,  -- Include the full identifier with version
  fa.benchmark    AS benchmark_identifier,
  fa.model_id,
  fa.score_raw,
  fa.score_ceiled,
  fbc.version,
  fbc.overall_order,
  fbc.root_parent,
  fbc.parent,
  fbc.meta_id,
  fbc.ceiling,
  fbc.ceiling_error,
  fbc.children,
  fbc.number_of_all_children,
  fbc.short_name,
  fa.is_leaf,
  fa.error,
  fa.comment,
  fa.start_timestamp,
  fa.end_timestamp,
  m.visual_degrees,
  m.id           AS model_pk,
  m.name         AS model_name,
  m.reference_id AS model_reference,
  m.public       AS public,
  m.competition  AS competition,
  m.domain       AS model_domain,
  fbc.domain     AS benchmark_domain,
  m.submission_id,
  fbc.depth,
  s.status       AS build_status,
  s.submitter_id AS submitter,
  s.timestamp    AS submission_timestamp,
  fbc.benchmark_author,
  fbc.benchmark_year,
  fbc.benchmark_url,
  fbc.benchmark_reference_identifier,
  fbc.benchmark_bibtex,
  fbc.visible   AS benchmark_visible,
  fbc.owner_id  AS benchmark_owner,
  m.public      AS model_public,
  m.owner_id    AS model_owner
FROM final_agg_scores fa
JOIN mv_final_benchmark_context fbc
  ON fbc.benchmark_type_id = fa.benchmark
JOIN brainscore_model m
  ON m.id = fa.model_id
LEFT JOIN brainscore_submission s
  ON s.id = m.submission_id;

DROP MATERIALIZED VIEW IF EXISTS mv_benchmark_minmax CASCADE;
CREATE MATERIALIZED VIEW mv_benchmark_minmax AS

WITH constants AS (
    SELECT 'engineering'::text AS engineering_root
),

benchmarks AS (
    SELECT DISTINCT
        ms.benchmark_id_version,
        CONCAT(ms.benchmark_identifier, '_v', ms.version, '_v', ms.version) AS bench_id,
        ms.benchmark_identifier,
        ms.version,
        ms.root_parent
    FROM
        mv_model_scores ms
),

valid_scores AS (
    SELECT
        ms.benchmark_id_version,
        CONCAT(ms.benchmark_identifier, '_v', ms.version, '_v', ms.version) AS bench_id,
        ms.benchmark_identifier,
        ms.version,
        ms.score_ceiled::float8 AS score_ceiled,
        ms.root_parent
    FROM
        mv_model_scores ms
    WHERE
        ms.public = TRUE
        AND ms.score_ceiled IS NOT NULL
        AND ms.score_ceiled::text <> 'NaN'
        AND ms.score_ceiled::float8 <> 0  -- Exclude zeros introduced during aggregation
),

minmax_scores AS (
    SELECT
        vs.benchmark_id_version,
        vs.bench_id,
        vs.benchmark_identifier,
        MIN(vs.score_ceiled) AS min_score_raw,
        MAX(vs.score_ceiled) AS max_score_raw,
        vs.root_parent
    FROM
        valid_scores vs
    GROUP BY
        vs.benchmark_id_version,
        vs.bench_id,
        vs.benchmark_identifier,
        vs.root_parent
)

SELECT
    b.benchmark_identifier,
    b.bench_id,
    b.benchmark_id_version,
    CASE
        WHEN mm.min_score_raw IS NULL THEN 0  -- No scores available
        WHEN mm.min_score_raw = mm.max_score_raw THEN 0  -- Zero range
        ELSE mm.min_score_raw
    END AS min_score,
    CASE
        WHEN mm.min_score_raw IS NULL THEN 1  -- No scores available
        WHEN mm.min_score_raw = mm.max_score_raw THEN 1  -- Zero range
        WHEN b.root_parent ILIKE '%' || constants.engineering_root || '%' THEN mm.max_score_raw * 2.5
        ELSE mm.max_score_raw
    END AS max_score
FROM
    benchmarks b
LEFT JOIN
    minmax_scores mm ON mm.bench_id = b.bench_id
CROSS JOIN
    constants;

DROP MATERIALIZED VIEW IF EXISTS mv_model_scores_enriched CASCADE;
CREATE MATERIALIZED VIEW mv_model_scores_enriched AS
WITH base AS (
  SELECT
    ms.*,
    bsfe.score_raw AS bs_score_raw,
    bsfe.score_ceiled AS bs_score_ceiled,
    -- Our chosen score:
    CASE
      WHEN ms.is_leaf AND ms.root_parent ILIKE '%engineering%' THEN bsfe.score_raw
      WHEN ms.is_leaf THEN bsfe.score_ceiled
      ELSE ms.score_ceiled
    END AS computed_score
  FROM mv_model_scores ms
  LEFT JOIN mv_base_scores_fixed_engineering bsfe
    ON bsfe.model_id = ms.model_id
   AND bsfe.benchmark_id = ms.benchmark_id
),
-- Compute median and best score per benchmark group using only valid numbers.
score_stats AS (
  SELECT DISTINCT ON (sub.bi)
    sub.bi,
    sub.ver,
    CASE WHEN COUNT(sub.valid_score) = 0 THEN 'NaN'::numeric
         ELSE percentile_cont(0.5) WITHIN GROUP (ORDER BY sub.valid_score)
    END AS median_score,
    COALESCE(MAX(sub.valid_score), 'NaN'::numeric) AS best_score
  FROM (
    SELECT
      b.benchmark_identifier AS bi,
      b.version AS ver,
      b.computed_score,
      -- SUGGESTION: The part below in particular might be producing discrepancies in the median score
      -- because nan and nulls are handled differently from legancy approach.
      -- This is more noticable in engineering benchmarks due to high failure rate (i.e. many NaN scores)
      CASE
        WHEN b.computed_score::text NOT ILIKE 'nan' THEN b.computed_score
        ELSE NULL
      END AS valid_score
    FROM base b
    -- Only take rows from public models
    WHERE b.public = True
  ) sub
  GROUP BY sub.bi, sub.ver
),
-- Compute the per-benchmark ranking using row_number(), treating NaN as NULL so they rank last.
-- This is used for model card benchmark tree when providing individual ranks for benchmark.
-- SUGGESTION: This doesn't really work. Should be refactored entirely. Would save around 1.5 seconds
-- when loading the model card page if can be successfully done in database.
ranked AS (
  SELECT
    b.benchmark_identifier AS bi,
    b.version AS ver,
    b.model_id,
    row_number() OVER (
      PARTITION BY b.benchmark_identifier, b.version
      ORDER BY
        CASE
          WHEN b.computed_score::text ILIKE 'nan' THEN NULL
          ELSE b.computed_score
        END DESC NULLS LAST
    ) AS benchmark_rank
  FROM base b
)
SELECT
  b.benchmark_id,
  b.benchmark_id_version,
  b.benchmark_identifier,
  b.model_id,
  b.score_raw,
  b.score_ceiled,
  b.version,
  b.overall_order,
  b.root_parent,
  b.parent,
  b.meta_id,
  b.ceiling,
  b.ceiling_error,
  b.children,
  b.number_of_all_children,
  b.short_name,
  b.is_leaf,
  b.error,
  b.comment,
  b.start_timestamp,
  b.end_timestamp,
  b.visual_degrees,
  b.model_pk,
  b.model_name,
  b.model_reference,
  b.public,
  b.competition,
  b.model_domain,
  b.benchmark_domain,
  b.submission_id,
  b.depth,
  b.build_status,
  b.submitter,
  b.submission_timestamp,
  b.benchmark_author,
  b.benchmark_year,
  b.benchmark_url,
  b.benchmark_reference_identifier,
  b.benchmark_bibtex,
  mmx.bench_id,
  b.benchmark_visible,
  b.benchmark_owner,
  b.model_public,
  b.model_owner,
  COALESCE(mmx.min_score, 0) AS min_score,
  COALESCE(mmx.max_score, 1) AS max_score,
  representative_color_sql_precomputed(
    b.computed_score::float,
    COALESCE(mmx.min_score, 0)::float,
    COALESCE(mmx.max_score, 1)::float,
    b.root_parent
  ) AS color,
  s.median_score,
  s.best_score,
  r.benchmark_rank
FROM base b
LEFT JOIN mv_benchmark_minmax mmx
  ON mmx.benchmark_identifier = b.benchmark_identifier
  AND mmx.benchmark_id_version = b.benchmark_identifier || '_v' || b.version
LEFT JOIN score_stats s
  ON s.bi = b.benchmark_identifier
 AND s.ver = b.version
LEFT JOIN ranked r
  ON r.bi = b.benchmark_identifier
 AND r.ver = b.version
 AND r.model_id = b.model_id;

DROP MATERIALIZED VIEW IF EXISTS mv_model_scores_json CASCADE;
CREATE MATERIALIZED VIEW mv_model_scores_json AS
WITH score_with_value AS (
    SELECT
        ms.*,
        b.score_raw AS base_score_raw,
        b.score_ceiled AS base_score_ceiled,
        CASE
            WHEN ms.is_leaf AND ms.root_parent ILIKE '%engineering%' THEN b.score_raw
            WHEN ms.is_leaf THEN b.score_ceiled
            ELSE ms.score_ceiled
        END AS score_ceiled_value,
        CASE
            WHEN ms.is_leaf THEN b.score_raw
            ELSE ms.score_raw
        END AS score_raw_value,
        to_jsonb(bm) AS meta,
        -- Version timeline data for wayback machine
        vt.valid_from AS version_valid_from,
        vt.valid_to AS version_valid_to,
        vt.is_current AS version_is_current
    FROM mv_model_scores_enriched ms
    LEFT JOIN mv_base_scores_fixed_engineering b
           ON b.benchmark_id = ms.benchmark_id
          AND b.model_id     = ms.model_id
    LEFT JOIN brainscore_benchmarkmeta bm
           ON bm.id = ms.meta_id
    -- Join version timeline for leaf benchmarks (parents don't have versions)
    LEFT JOIN mv_version_timeline vt
           ON vt.benchmark_type_id = ms.benchmark_identifier
          AND vt.version = ms.version
          AND ms.is_leaf = TRUE
    -- SUGGESTION: This isn't necessary however is a catch if we have overlapping identifiers between domains.
    WHERE ms.benchmark_domain = ms.model_domain
),
-- This determines the JSON structure for how scoring is organized for each model.
-- Was used to replicate ScoreDisplay namedTuple that was originally used by _get_context but provides
-- much more metadata.
-- SUGGESTION: Certain fields could be renamed for clarity. The field names were used
-- to minimize the changes to the Django Template Logic.
score_json AS (
    SELECT
        model_id,
        jsonb_agg(
            jsonb_build_object(
                -- Flat benchmark_type_id (optimized structure from master)
                'benchmark_type_id', benchmark_identifier,
                'versioned_benchmark_identifier', benchmark_identifier || '_v' || version,
                'score_ceiled',
                  CASE
                    WHEN score_ceiled_value IS NULL THEN ''
                    WHEN score_ceiled_value::text ILIKE 'nan' THEN 'X'
                    WHEN score_ceiled_value >= 1
                        THEN TO_CHAR( round(score_ceiled_value::numeric, 1)   -- 1.27 → 1.3
                                    , 'FM0.0')                               -- always "#.0"
                    -- Store 3 decimal places for detail pages (compare, model card, benchmark)
                    -- Leaderboard JS formats to 2 decimals at display time via toFixed(2)
                    WHEN score_ceiled_value < 1 THEN TRIM(LEADING '0' FROM TO_CHAR(ROUND(score_ceiled_value::numeric, 3), 'FM0.000'))
                    ELSE TO_CHAR(ROUND(score_ceiled_value::numeric, 3), 'FM0.000')
                  END,
                'error', error,
                'end_timestamp', end_timestamp,
                'is_complete', CASE WHEN score_ceiled_value IS NULL THEN 0 ELSE 1 END,
                -- Wayback machine: version timeline data (from wayback branch)
                'version_valid_from', version_valid_from,
                'version_valid_to', version_valid_to,
                'version_is_current', version_is_current,
                -- Wayback machine: historical versions (scores from older benchmark versions)
                'historical_versions', (
                    SELECT jsonb_object_agg(
                        hv.version::text,
                        jsonb_build_object(
                            'value', CASE
                                WHEN swv.root_parent ILIKE '%engineering%' THEN hs.score_raw
                                ELSE hs.score_ceiled
                            END,
                            'score_raw', hs.score_raw,
                            'timestamp', hs.end_timestamp,
                            'version', hv.version,
                            'version_valid_from', hvt.valid_from,
                            'version_valid_to', hvt.valid_to
                        )
                    )
                    FROM brainscore_benchmarkinstance hv
                    JOIN brainscore_score hs
                        ON hs.benchmark_id = hv.id
                        AND hs.model_id = swv.model_id
                    JOIN mv_version_timeline hvt
                        ON hvt.instance_id = hv.id
                    WHERE hv.benchmark_type_id = swv.benchmark_identifier
                        AND hv.version < swv.version
                        AND swv.is_leaf = TRUE
                )
            )
            ORDER BY overall_order
        ) AS scores
    FROM score_with_value swv
    GROUP BY model_id
)
SELECT
    model_id,
    scores
FROM score_json;

DROP MATERIALIZED VIEW IF EXISTS mv_final_model_context CASCADE;
CREATE MATERIALIZED VIEW mv_final_model_context AS
WITH
  -- SUGGESTION: This is a bit of a mess. Consider refactoring.
  -- These CTEs for the model_meta and submission_meta do not provide
  -- utility vs normal joins
  model_meta AS (
    SELECT
      m.id,
      m.name,
      m.reference_id,
      m.public,
      m.competition,
      m.domain,
      m.owner_id,
      m.submission_id,
      m.visual_degrees
    FROM brainscore_model m
  ),
  submission_meta AS (
    SELECT
      s.id AS submission_id,
      s.status AS build_status,
      s.submitter_id,
      s.timestamp,
      s.jenkins_id
    FROM brainscore_submission s
  ),
  -- Ranking models based on "average_<domain>" benchmarks if they are public.
  -- SUGGESTION:This is currently not used in the Django index.py as private leaderboards
  -- necessitate re-ranking. If re-ranking is not needed, this would have
  -- sped up the leaderboard view by a couple hundred milliseconds. Consider still keeping
  -- this to quickly see top models per domain from within the database.
  model_ranks AS (
      SELECT
        ms.model_id,
        ms.model_domain,
        ms.comment,
        RANK() OVER (
          PARTITION BY ms.model_domain
          ORDER BY
            CASE
              WHEN ms.score_ceiled IS NOT NULL AND ms.score_ceiled::text NOT ILIKE 'nan' THEN 0
              WHEN ms.score_ceiled IS NOT NULL AND ms.score_ceiled::text ILIKE 'nan' THEN 1
              WHEN ms.score_ceiled IS NULL THEN 2
            END ASC,
            ms.score_ceiled DESC
        ) AS rank
      FROM mv_model_scores_enriched ms
      WHERE ms.benchmark_identifier = 'average_' || ms.model_domain
        AND ms.public = TRUE  -- Only rank public models
    ),
  reference_meta AS (
    SELECT
      r.id AS reference_id,
      r.author,
      r.year,
      r.url,
      r.bibtex
    FROM brainscore_reference r
  ),

  -- Hacky CTEs for layers extraction, processing and storing into JSONB.
  -- Necessary because layer information is stored in a piece-wise manner in
  -- the brainscore_score.comment field. Could be cleaned up.
  -- SUGGESTION: This orders the layers in alphabetical order. In Django, we
  -- reorder the layers based on V1>V2>V4>IT. Consider adding it to this step
  -- and removing it from Django.
  layer_comments AS (
    SELECT
      ms.model_id,
      ms.overall_order,
      -- Extract and clean the layers data from the comment
      REPLACE(SUBSTRING(ms.comment FROM LENGTH('layers: ') + 1), '''', '"') AS layers_json_str
    FROM
      mv_model_scores_enriched ms
    WHERE
      ms.comment IS NOT NULL AND ms.comment LIKE 'layers: %'
  ),
  layer_comments_parsed AS (
    SELECT
      model_id,
      overall_order,
      layers_json_str,
      -- Parse the layers_json_str into JSONB
      CASE
        WHEN layers_json_str IS NOT NULL THEN layers_json_str::jsonb
        ELSE NULL
      END AS layers_jsonb
    FROM
      layer_comments
    WHERE
      layers_json_str IS NOT NULL
  ),
  layer_keys AS (
    SELECT
      lc.model_id,
      lc.overall_order,
      kv.key AS region,
      kv.value AS layer
    FROM
      layer_comments_parsed lc,
      jsonb_each_text(lc.layers_jsonb) AS kv(key, value)
  ),
  layer_keys_ordered AS (
    SELECT
      lk.model_id,
      lk.region,
      lk.layer,
      ROW_NUMBER() OVER (PARTITION BY lk.model_id, lk.region ORDER BY lk.overall_order DESC) AS rn
    FROM
      layer_keys lk
  ),
  merged_layers AS (
    SELECT
      model_id,
      region,
      layer
    FROM
      layer_keys_ordered
    WHERE
      rn = 1
  ),
  region_order AS (
    SELECT
      identifier AS region,
      "order" AS region_order  -- "order" is a reserved SQL keyword, so use quotes to specify it is a column name
    FROM brainscore_benchmarktype
  ),
  ordered_layers AS (
    SELECT
      ml.model_id,
      ml.region,
      ml.layer,
      COALESCE(ro.region_order, 0) AS region_order
    FROM
      merged_layers ml
    LEFT JOIN
      region_order ro ON ml.region = ro.region
  ),
  final_layers AS (
    SELECT
      model_id,
      jsonb_object_agg(region, layer ORDER BY region_order) AS layers
    FROM
      ordered_layers
    GROUP BY
      model_id
  )

SELECT
  mm.id AS model_id,
  mm.name,
  rm.author,
  rm.year,
  rm.url,
  (rm.author || ' et al., ' || rm.year) AS reference_identifier,
  rm.bibtex,
  to_jsonb(u.*) AS "user",
  to_jsonb(u.*) AS "owner",
  mm.public,
  mm.competition,
  mm.domain,
  mm.visual_degrees,
  fl.layers,  -- Include layers from 'final_layers'
  mr.rank,
  sc.scores,
  sm.build_status,
  to_jsonb(u2.*) AS "submitter",
  mm.submission_id,
  sm.jenkins_id,
  sm.timestamp,
  u2.id AS user_id,
  NULL::INTEGER AS primary_model_id,
  0 AS num_secondary_models,
  -- Model metadata for filters and cards: v2 record first, v1 brainscore_modelmeta as fallback
  jsonb_build_object(
    -- v2 family expanded into the v1 filter tags, plus RNN when v2 marks the model recurrent; unmapped families fall back to v1
    'architecture', CASE WHEN md.architecture_family IN ('convolutional_neural_network', 'vision_transformer',
        'hybrid_convolutional_transformer', 'recurrent_convolutional_neural_network', 'hybrid_biological_convolutional',
        'raw_pixels')
      THEN concat_ws(', ',
        CASE WHEN md.architecture_family NOT IN ('vision_transformer', 'raw_pixels') THEN 'DCNN' END,
        CASE WHEN md.architecture_family IN ('vision_transformer', 'hybrid_convolutional_transformer') THEN 'Transformer' END,
        CASE WHEN md.architecture_family = 'hybrid_convolutional_transformer' THEN 'Hybrid' END,
        CASE WHEN md.architecture_family = 'recurrent_convolutional_neural_network' OR md.recurrent THEN 'RNN' END,
        CASE WHEN md.architecture_family = 'raw_pixels' THEN 'Pixels' END)
      ELSE mm2.architecture END,
    'model_family', mm2.model_family,
    'total_parameter_count', COALESCE(md.parameter_count, mm2.total_parameter_count),
    'trainable_parameter_count', mm2.trainable_parameter_count,
    'total_layers', mm2.total_layers,
    'trainable_layers', mm2.trainable_layers,
    'model_size_mb', mm2.model_size_mb,
    'training_dataset', mm2.training_dataset,
    'task_specialization', mm2.task_specialization,
    'brainscore_link', mm2.brainscore_link,
    'hugging_face_link', mm2.hugging_face_link,
    'runnable', mm2.runnable,
    'extra_notes', mm2.extra_notes
  ) AS model_meta
FROM model_meta mm
LEFT JOIN brainscore_user u ON mm.owner_id = u.id
LEFT JOIN submission_meta sm ON mm.submission_id = sm.submission_id
LEFT JOIN brainscore_user u2 ON sm.submitter_id = u2.id
LEFT JOIN model_ranks mr ON mm.id = mr.model_id
LEFT JOIN mv_model_scores_json sc ON mm.id = sc.model_id
LEFT JOIN reference_meta rm ON mm.reference_id = rm.reference_id
LEFT JOIN final_layers fl ON mm.id = fl.model_id
LEFT JOIN brainscore_modelmeta mm2 ON mm.id = mm2.model_id
LEFT JOIN brainscore_model_metadata md
  ON lower(md.domain) = lower(mm.domain) AND lower(md.identifier) = lower(mm.name)
WHERE
  -- Remove models with no valid scores (to be consistent with legacy implementation)
  -- At least one score is valid (not '', not 'X', not NULL, not 'NaN')
  EXISTS (
    SELECT 1
    FROM jsonb_array_elements(sc.scores) AS score
    WHERE
      (score->>'score_ceiled') IS NOT NULL
      AND (score->>'score_ceiled') <> 'X'
  );
