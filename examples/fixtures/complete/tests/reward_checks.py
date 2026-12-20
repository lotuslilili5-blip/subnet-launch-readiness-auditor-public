from reward import reward

def test_reward_scores_response():
    assert reward("response") == 1.0
    assert reward("") == 0.0
