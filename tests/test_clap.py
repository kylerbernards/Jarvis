from clap import ClapDetector

BLOCK = 0.02


def run(levels, detector=None):
    d = detector or ClapDetector()
    hits = []
    for i, lvl in enumerate(levels):
        if d.feed(lvl, i * BLOCK):
            hits.append(i * BLOCK)
    return hits


def quiet(seconds):
    return [0.005] * int(seconds / BLOCK)


def clap():
    return [0.4, 0.2]  # 40 ms spike


def test_double_clap_triggers_once():
    levels = quiet(1) + clap() + quiet(0.3) + clap() + quiet(1)
    assert len(run(levels)) == 1


def test_single_clap_does_not_trigger():
    assert run(quiet(1) + clap() + quiet(2)) == []


def test_claps_too_far_apart_do_not_trigger():
    assert run(quiet(1) + clap() + quiet(1.5) + clap() + quiet(1)) == []


def test_sustained_noise_is_not_a_clap():
    talking = [0.3] * 25  # half a second of loud sound
    assert run(quiet(1) + talking + quiet(0.3) + talking + quiet(1)) == []


def test_cooldown_blocks_immediate_retrigger():
    pair = clap() + quiet(0.3) + clap()
    levels = quiet(1) + pair + quiet(0.5) + pair + quiet(1)
    assert len(run(levels)) == 1


def test_loud_room_raises_the_bar():
    noisy = [0.08] * 50
    weak_clap = [0.15, 0.1]
    assert run(noisy + weak_clap + [0.08] * 15 + weak_clap + noisy) == []


def test_wake_lines_and_interface_command():
    import configparser

    import ultron_launcher as ul

    assert ul.is_wake("WAKE 0.82\n") and not ul.is_wake("READY") and not ul.is_wake("")
    cfg = configparser.ConfigParser()
    cfg.read_dict({"ultron": {"server_url": "https://x.example/", "token": "a b/c"}})
    cmd = ul.interface_command(cfg["ultron"], "msedge.exe")
    assert cmd[0] == "msedge.exe" and "--app=https://x.example/hud#key=a%20b%2Fc" in cmd
    assert "--autoplay-policy=no-user-gesture-required" in cmd


def test_quiet_mic_can_be_tuned_to_hear_soft_claps():
    # a very quiet mic can still work if its settings are lowered on purpose
    hush = [0.0004] * 50
    soft_clap = [0.005, 0.003]
    levels = hush + soft_clap + [0.0004] * 15 + soft_clap + hush
    assert len(run(levels, ClapDetector(sensitivity=6, min_level=0.002))) == 1
    assert run(levels) == []  # with the approved settings soft taps are ignored


def test_choppy_talking_does_not_trigger():
    syllable = [0.006, 0.004]
    gap = [0.0003] * 8
    talk = (syllable + gap) * 12
    assert run([0.0003] * 50 + talk + [0.0003] * 50) == []
