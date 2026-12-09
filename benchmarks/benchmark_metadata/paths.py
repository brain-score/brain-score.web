"""Benchmark card paths of each benchmark type, in card order (design 2.4, 7.1).

The paths of ``PATH_SETS`` in card order, the field kinds of ``FIELD_SPECS`` and the paths of
``BENCHMARK_TOKENS`` of ``brainscore_core.metadata``. Pages that only
show metadata must not import ``brainscore_core``: the website runs without it.
``test_benchmark_card.CoreDriftGuardTests`` fails when core changes these lists.
"""

# Card order (Layout round 1): the header paths, then the key facts a reader scans for,
# then the detailed sections. ``build_card`` shows the header paths in the heading and
# in the provenance box, never as rows. The drift guard compares these as sets with core.
# Shown in the heading (summary), the provenance box (overall confidence)
# or inside a key fact (DOI in the citation, data access in public data).
HEADER_PATHS = (
    '/common/summary',
    '/common/overall_confidence',
    '/common/doi',
    '/common/data_access',
)

NEURAL_KEY_FACTS = (
    '/common/benchmark_type',
    '/recording/brain_region',
    '/subjects/species',
    '/subjects/number_of_subjects',
    '/recording/modality',
    '/recording/number_of_neurons_or_sites',
    '/subjects/task_during_recording',
    '/common/stimulus_count',
    '/common/metric_type',
    '/reliability/ceiling/ceiling_value',
    '/common/data_public',
    '/common/citation',
    '/common/dataset',
    '/common/benchmark_version',
    '/common/date_added',
)

BEHAVIORAL_KEY_FACTS = (
    '/common/benchmark_type',
    '/experimental_paradigm/paradigm',
    '/subjects/species_of_subject',
    '/subjects/number_of_subjects',
    '/experimental_paradigm/response_format',
    '/common/stimulus_count',
    '/common/metric_type',
    '/reliability/ceiling/ceiling_value',
    '/common/data_public',
    '/common/citation',
    '/common/dataset',
    '/common/benchmark_version',
    '/common/date_added',
)

NEURAL_DETAILS = (
    '/subjects/sex',
    '/subjects/age',
    '/subjects/awake_or_anesthetized',
    '/recording/hemisphere',
    '/recording/field_strength',
    '/recording/tr',
    '/stimulus_presentation/visual_degrees',
    '/stimulus_presentation/presentation_duration',
    '/stimulus_presentation/repetitions_per_image',
    '/stimulus_presentation/fixation_requirement',
    '/response_processing/time_window',
    '/response_processing/binning_sorting_normalization',
    '/evaluation/mapping_and_comparison/mapping_method',
    '/evaluation/mapping_and_comparison/mapping_hyperparameters',
    '/evaluation/mapping_and_comparison/comparison_metric',
    '/evaluation/data_splits/cross_validation',
    '/evaluation/data_splits/split_unit',
    '/evaluation/data_splits/stratification',
    '/evaluation/data_splits/train_test_overlap',
    '/reliability/ceiling/ceiling_summary',
    '/reliability/ceiling/ceiling_method',
    '/reliability/ceiling/ceiling_error',
    '/reliability/ceiling/consistency_metric',
    '/reliability/ceiling/correction',
    '/reliability/ceiling/number_of_splits',
    '/reliability/ceiling/aggregation',
    '/reliability/ceiling/unit_of_reliability',
    '/reliability/ceiling/reliability_threshold',
    '/reliability/ceiling/temporal',
    '/reliability/noise/noise_ceiling_method',
    '/reliability/noise/paper_reported_reliability',
    '/reliability/noise/signal_to_noise_ratio',
    '/reliability/repeats_and_coverage/repetitions_per_stimulus',
    '/reliability/repeats_and_coverage/number_of_trials_total',
    '/reliability/repeats_and_coverage/number_of_stimuli_with_repeats',
    '/reliability/repeats_and_coverage/number_of_trials_per_subject',
    '/reliability/unit_inclusion_and_stability/unit_inclusion_criteria',
    '/reliability/unit_inclusion_and_stability/units_before_after_filtering',
    '/reliability/session_structure/session_structure',
    '/reliability/session_structure/drift_handling',
    '/reliability/session_structure/subject_variability_handling',
    '/reliability/description/what_limits_reliability',
    '/common/data_normalized',
    '/common/metric_reference',
)

BEHAVIORAL_DETAILS = (
    '/subjects/subject_expertise',
    '/subjects/age_range',
    '/subjects/trials_per_subject',
    '/subjects/exclusion_criteria',
    '/subjects/compensation_or_reward',
    '/experimental_paradigm/number_of_response_options',
    '/experimental_paradigm/response_modality',
    '/experimental_paradigm/instructions',
    '/experimental_paradigm/feedback',
    '/experimental_paradigm/practice_trials',
    '/stimulus_presentation/visual_degrees',
    '/stimulus_presentation/presentation_duration',
    '/stimulus_presentation/masking',
    '/stimulus_presentation/response_window',
    '/stimulus_presentation/viewing_conditions',
    '/stimulus_presentation/trial_order',
    '/stimulus_presentation/condition_manipulation',
    '/measurements/dependent_measures',
    '/measurements/reaction_time_recorded',
    '/measurements/confidence_recorded',
    '/measurements/trials_per_image',
    '/measurements/trials_per_subject_per_image',
    '/image_level/consistency_metric',
    '/image_level/human_human_ceiling',
    '/evaluation/mapping_and_comparison/mapping_method',
    '/evaluation/mapping_and_comparison/mapping_hyperparameters',
    '/evaluation/mapping_and_comparison/comparison_metric',
    '/evaluation/data_splits/cross_validation',
    '/evaluation/data_splits/split_unit',
    '/evaluation/data_splits/stratification',
    '/evaluation/data_splits/train_test_overlap',
    '/reliability/ceiling/ceiling_summary',
    '/reliability/ceiling/ceiling_method',
    '/reliability/ceiling/ceiling_error',
    '/reliability/ceiling/consistency_metric',
    '/reliability/ceiling/correction',
    '/reliability/ceiling/number_of_splits',
    '/reliability/ceiling/aggregation',
    '/reliability/ceiling/unit_of_reliability',
    '/reliability/ceiling/reliability_threshold',
    '/reliability/ceiling/temporal',
    '/reliability/noise/noise_ceiling_method',
    '/reliability/noise/paper_reported_reliability',
    '/reliability/repeats_and_coverage/repetitions_per_stimulus',
    '/reliability/repeats_and_coverage/number_of_trials_total',
    '/reliability/repeats_and_coverage/number_of_stimuli_with_repeats',
    '/reliability/repeats_and_coverage/number_of_trials_per_subject',
    '/reliability/unit_inclusion_and_stability/unit_inclusion_criteria',
    '/reliability/unit_inclusion_and_stability/units_before_after_filtering',
    '/reliability/session_structure/session_structure',
    '/reliability/session_structure/drift_handling',
    '/reliability/session_structure/subject_variability_handling',
    '/reliability/description/what_limits_reliability',
    '/common/data_normalized',
    '/common/metric_reference',
)

KEY_FACTS = {
    'neural': NEURAL_KEY_FACTS,
    'behavioral': BEHAVIORAL_KEY_FACTS,
}

DETAILS = {
    'neural': NEURAL_DETAILS,
    'behavioral': BEHAVIORAL_DETAILS,
}

# Every path of a type, in card order.
PATH_SETS = {
    kind: HEADER_PATHS + KEY_FACTS[kind] + DETAILS[kind] for kind in ('neural', 'behavioral')
}

BOOLEAN_PATHS = frozenset({
    '/measurements/confidence_recorded',
    '/measurements/reaction_time_recorded',
    '/reliability/ceiling/temporal',
    '/stimulus_presentation/fixation_requirement',
    '/stimulus_presentation/masking',
})

NUMBER_PATHS = frozenset({
    '/common/benchmark_version',
    '/common/stimulus_count',
    '/experimental_paradigm/number_of_response_options',
    '/image_level/human_human_ceiling',
    '/recording/field_strength',
    '/recording/number_of_neurons_or_sites',
    '/recording/tr',
    '/reliability/ceiling/ceiling_value',
    '/reliability/ceiling/number_of_splits',
    '/stimulus_presentation/presentation_duration',
    '/stimulus_presentation/visual_degrees',
    '/subjects/number_of_subjects',
})

# Paths whose value is a controlled word: the card shows the word with its label.
TOKEN_PATHS = frozenset({
    '/common/benchmark_type',
    '/common/data_normalized',
    '/common/data_public',
    '/common/overall_confidence',
    '/evaluation/data_splits/train_test_overlap',
    '/experimental_paradigm/feedback',
    '/recording/brain_region',
    '/recording/hemisphere',
    '/reliability/ceiling/correction',
    '/reliability/ceiling/unit_of_reliability',
    '/subjects/awake_or_anesthetized',
    '/subjects/species',
    '/subjects/species_of_subject',
    '/subjects/subject_expertise',
})
