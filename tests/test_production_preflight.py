from scripts.production_preflight import (
    EXPECTED_BUILD_JOB_COLUMNS,
    _valid_docker_image_id,
)


def test_docker_image_id_validator_accepts_sha256_config_id():
    assert _valid_docker_image_id("sha256:" + ("a" * 64))


def test_docker_image_id_validator_rejects_mutable_tags_and_malformed_values():
    assert not _valid_docker_image_id("unfold-build-runner:latest")
    assert not _valid_docker_image_id("sha256:" + ("A" * 64))
    assert not _valid_docker_image_id("sha256:" + ("a" * 63))
    assert not _valid_docker_image_id("")


def test_preflight_requires_queue_time_manifest_and_execution_evidence_columns():
    assert {
        "source_json",
        "evidence_json",
        "build_manifest_json",
        "build_manifest_sha256",
        "runner_profile",
        "runner_image_reference",
    } <= set(EXPECTED_BUILD_JOB_COLUMNS)
