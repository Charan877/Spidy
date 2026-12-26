"""Regression tests for emotional prosody delivery (same SPIDY voice)."""

from __future__ import annotations

from prosody_engine import DeliveryProfile, ProsodyEngine


def test_classifies_all_emotional_deliveries():
    eng = ProsodyEngine()
    cases = [
        ("I'm so glad that worked out, wonderful job!", DeliveryProfile.HAPPY),
        ("That breakthrough is amazing! It finally worked!!", DeliveryProfile.EXCITED),
        ("I'm curious how did that behave on your machine?", DeliveryProfile.CURIOUS),
        ("I hear you, that sounds frustrating. Take your time, don't worry.", DeliveryProfile.EMPATHETIC),
        ("I'm sorry to hear about that tough break, it's really disappointing.", DeliveryProfile.SAD),
        ("Everything is verified and confirmed. All set and ready to go.", DeliveryProfile.CONFIDENT),
        ("This is an important security risk because of the architecture trade-off.", DeliveryProfile.SERIOUS),
        ("Haha, plot twist — just a tiny problem, easy peasy!", DeliveryProfile.PLAYFUL),
        ("I'm feeling exhausted and drained today, running on empty.", DeliveryProfile.EXHAUSTED),
        ("Ugh, this keeps failing and it's still broken.", DeliveryProfile.FRUSTRATED),
        ("I'm confused, that doesn't make sense to me.", DeliveryProfile.CONFUSED),
        ("Whoa, I didn't expect that result!", DeliveryProfile.SURPRISED),
        ("I'm worried that change might break the saved files.", DeliveryProfile.WORRIED),
        ("Take a breath, no rush — let's take it step by step.", DeliveryProfile.CALM),
        ("You've got this! Let's keep going and ship it.", DeliveryProfile.MOTIVATED),
    ]
    for text, expected in cases:
        got = eng.classify_response_emotion(text)
        assert got == expected, f"Expected {expected} for {text!r}, got {got}"


def test_conversational_context_does_not_mirror_frustration_or_overload_tired_user():
    eng = ProsodyEngine()
    calm_reply = eng.classify_response_emotion(
        "Let's fix this together.",
        context={"user_text": "I'm so frustrated, this keeps failing!"},
    )
    assert calm_reply in (DeliveryProfile.CALM, DeliveryProfile.EMPATHETIC)

    gentle_reply = eng.classify_response_emotion(
        "That finally worked!!",
        context={"user_text": "I'm exhausted after a long day."},
    )
    assert gentle_reply not in (DeliveryProfile.EXCITED, DeliveryProfile.PLAYFUL)


def test_negation_guard_prevents_false_happy():
    eng = ProsodyEngine()
    got = eng.classify_response_emotion("I'm not happy about that error.")
    assert got not in (DeliveryProfile.HAPPY, DeliveryProfile.EXCITED)


def test_parameters_stay_bounded_and_distinct():
    eng = ProsodyEngine(default_voice="af_heart")
    for prof in DeliveryProfile:
        spd = eng.PROFILE_SPEEDS[prof]
        pch = int(eng.PROFILE_PITCHES[prof].replace("Hz", "").replace("+", ""))
        vol = int(eng.PROFILE_VOLUMES[prof].replace("%", "").replace("+", ""))
        assert 0.80 <= spd <= 1.18, f"Speed out of bounds for {prof}: {spd}"
        assert -10 <= pch <= 12, f"Pitch out of bounds for {prof}: {pch}"
        assert -25 <= vol <= 15, f"Volume out of bounds for {prof}: {vol}"
    # Verify key contrasting emotions are clearly separated acoustically
    assert eng.PROFILE_SPEEDS[DeliveryProfile.EXCITED] > eng.PROFILE_SPEEDS[DeliveryProfile.HAPPY] > eng.PROFILE_SPEEDS[DeliveryProfile.EXHAUSTED]
    assert eng.PROFILE_VOLUMES[DeliveryProfile.EXCITED] != eng.PROFILE_VOLUMES[DeliveryProfile.SAD]
    assert eng.default_voice == "af_heart"


def test_reset_emotion_recovers_neutral_after_interruption():
    eng = ProsodyEngine()
    plans = eng.plan_speech("That breakthrough is amazing! It finally worked!!")
    assert plans and eng.active_profile == DeliveryProfile.EXCITED
    # Fresh NEUTRAL -> EXCITED turn is smoothly damped (0.72 * +12% -> +9%)
    assert plans[0].volume == "+9%"
    eng.reset_emotion()
    assert eng.active_profile == DeliveryProfile.NEUTRAL


def test_sentence_boundaries_preserve_response_emotion():
    eng = ProsodyEngine()
    curious_plans = eng.plan_speech("I'm curious about this pattern. How did that behave on your machine?")
    assert len(curious_plans) == 2
    assert all(p.profile == DeliveryProfile.CURIOUS for p in curious_plans)

    sad_plans = eng.plan_speech("I'm sorry to hear about that tough break. It's really disappointing.")
    assert len(sad_plans) == 2
    assert all(p.profile == DeliveryProfile.SAD for p in sad_plans)

    empathy_plans = eng.plan_speech("I hear you, that sounds frustrating. Should we take a break?")
    assert len(empathy_plans) == 2
    assert all(p.profile == DeliveryProfile.EMPATHETIC for p in empathy_plans)


def test_conversational_transitions_exam_and_relief():
    eng = ProsodyEngine()
    p1, i1 = eng.infer_conversational_intent(user_text="I failed my exam today.")
    assert p1 == DeliveryProfile.EMPATHETIC
    assert 0.5 < i1 <= 0.8

    # Follow-up opportunity shifts smoothly to MOTIVATED with damped initial intensity
    p2, i2 = eng.infer_conversational_intent(user_text="I have another opportunity and want to prepare.")
    assert p2 == DeliveryProfile.MOTIVATED
    assert i2 < 0.7

    # Repeated same emotion builds intensity naturally
    p3, i3 = eng.infer_conversational_intent(user_text="Let's prepare the study plan.")
    assert p3 == DeliveryProfile.MOTIVATED or p3 == DeliveryProfile.NEUTRAL

    # Neutral input with no emotional signal falls back to NEUTRAL
    p4, i4 = eng.infer_conversational_intent(user_text="List the files in this folder.", assistant_text="There are four files.")
    assert p4 == DeliveryProfile.NEUTRAL
    assert i4 == 0.0

    # Frustration -> relief transition
    eng.reset_emotion(clear_history=True)
    pf, _ = eng.infer_conversational_intent(user_text="I'm frustrated, this keeps failing.")
    assert pf in (DeliveryProfile.CALM, DeliveryProfile.EMPATHETIC)
    pr, _ = eng.infer_conversational_intent(user_text="Oh, it finally worked! What a relief.")
    assert pr == DeliveryProfile.HAPPY


def test_reset_clears_trajectory_and_tone_guidance():
    eng = ProsodyEngine()
    eng.infer_conversational_intent(user_text="I failed my exam today.")
    assert eng._recent_emotions
    assert "empath" in eng.get_response_tone_guidance("I failed my exam today.").lower()
    assert eng.get_response_tone_guidance("What is 2 + 2?") == ""
    eng.reset_emotion(clear_history=True)
    assert eng.active_profile == DeliveryProfile.NEUTRAL
    assert eng._recent_emotions == []
