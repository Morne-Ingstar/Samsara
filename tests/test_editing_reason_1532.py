import pytest

from samsara import ai_preferences as ai


GENERIC_REASON = "Ava needs consent for this provider; turn on Ava in Settings > Ava / Cloud."
EDITING_REASON = (
    "Voice editing is not approved for this provider yet. "
    "Choose Review and accept in Settings > Ava."
)


@pytest.fixture(params=["local", "cloud"])
def ava_only(request):
    policy = request.param
    config = {
        "ollama": {"host": "http://127.0.0.1:11434", "model": "test-model"},
        "cloud_llm": {"provider": "deepseek", "api_key": "fixture-only"},
    }
    provider = ai.provider_for(config, policy)
    consent = ai.accept_consent(
        config, features=("ava",), provider=provider, cloud=policy == "cloud",
        accepted_at="explicit-accept",
    )
    config = ai.apply_preferences(
        config, policy=policy, ava=True, consent=consent,
        local_model="test-model" if policy == "local" else None,
    )
    config["ava_edit"]["enabled"] = True
    return config, provider


def test_editing_permission_is_the_only_blocker(ava_only):
    config, provider = ava_only
    assert ai.effective_state(config, "ava", ready=True).allowed
    state = ai.effective_state(config, "editing", ready=True)
    assert state == ai.EffectiveState("setup-pending", EDITING_REASON, provider)
    assert not state.allowed


@pytest.mark.parametrize("ready", [False, None])
def test_editing_keeps_old_reason_if_ava_is_not_ready(ava_only, ready):
    config, provider = ava_only
    assert not ai.effective_state(config, "ava", ready=ready).allowed
    assert ai.effective_state(config, "editing", ready=ready) == ai.EffectiveState(
        "setup-pending", GENERIC_REASON, provider,
    )


def test_editing_keeps_old_reason_if_ava_is_disabled(ava_only):
    config, provider = ava_only
    config["ava_command_session"]["enabled"] = False
    assert ai.effective_state(config, "editing", ready=True) == ai.EffectiveState(
        "setup-pending", GENERIC_REASON, provider,
    )


def test_both_features_keep_old_reason_without_provider_consent(ava_only):
    config, provider = ava_only
    del config["ava"]["consent"]
    for feature in ("ava", "editing"):
        assert ai.effective_state(config, feature, ready=True) == ai.EffectiveState(
            "setup-pending", GENERIC_REASON, provider,
        )
