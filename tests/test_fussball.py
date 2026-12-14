"""Tests für fussball.py: Ballphysik, Schiessen, Passen, Kurve, Tore, Zweikämpfe und Eingabe (ohne Fenster)."""
import os
import random

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame = pytest.importorskip("pygame")

import fussball as fb  # noqa: E402
from fussball import Controls, Vector2  # noqa: E402


class NoRandom(random.Random):
    """Zufall, der nie zuschlägt: Zweikämpfe scheitern, Abwehr daneben."""

    def random(self):
        return 0.99

    def uniform(self, a, b):
        return (a + b) / 2


class AlwaysRandom(NoRandom):
    def random(self):
        return 0.0


def play_match(rng=None):
    """Ein Spiel im Spielzustand: Anstosspause vorbei, der blaue Anstosser (du) hat den Ball."""
    match = fb.Match(rng or NoRandom())
    match.state = 'play'
    return match


def clear_field(match, frozen=True):
    """Alle ausser dem gesteuerten Spieler in die Ecken und ohne Ball, damit nichts stört.

    Mit frozen stehen die Computerspieler still (auch die Torhüter), sonst laufen sie nach ihrer Logik weiter.
    """
    for p in match.players:
        if p is not match.controlled:
            p.pos = Vector2(fb.PITCH.left + 30 + p.index * 25, fb.PITCH.top + 8 if p.team == fb.BLUE else fb.PITCH.bottom - 8)
            p.vel = Vector2()
    if frozen:
        match.ai_velocity = lambda p, dt: Vector2()
    match.carrier = None
    match.ball.vel = Vector2()


def step(match, seconds, controls=None):
    for _ in range(round(seconds / fb.STEP)):
        match.update(fb.STEP, controls)


def give_ball(match, player):
    match.controlled = player
    match.carrier = player
    match.ball.pos = player.pos + player.facing * fb.CARRY_DIST


@pytest.fixture
def match():
    m = play_match()
    m.update_chasers()
    return m


# ---------------------------------------------------------------- Aufstellung und Anstoss


def test_five_players_per_team_with_one_keeper_each(match):
    for team in (fb.BLUE, fb.RED):
        players = match.players_of(team)
        assert len(players) == 5 and sum(p.keeper for p in players) == 1


def test_kickoff_blue_front_player_has_the_ball_and_is_controlled():
    m = fb.Match(NoRandom())
    assert m.state == 'kickoff' and m.carrier is m.controlled
    assert m.carrier.team == fb.BLUE and m.carrier.index == 4
    assert m.ball.pos == m.carrier.pos + m.carrier.facing * fb.CARRY_DIST


def test_kickoff_pause_ends_and_play_starts():
    m = fb.Match(NoRandom())
    step(m, fb.KICKOFF_PAUSE + 0.1)
    assert m.state == 'play'


def test_nobody_moves_during_the_kickoff_pause():
    m = fb.Match(NoRandom())
    before = [Vector2(p.pos) for p in m.players]
    step(m, 0.5, Controls(move=Vector2(1, 0)))
    assert [p.pos for p in m.players] == before


def test_teams_start_on_their_own_half():
    m = fb.Match(NoRandom())
    assert all(p.pos.x < fb.PITCH.centerx + 5 for p in m.players_of(fb.BLUE))
    assert all(p.pos.x > fb.PITCH.centerx - 5 for p in m.players_of(fb.RED))


# ---------------------------------------------------------------- Laufen und Ball am Fuss


def test_player_with_ball_is_slower_than_without(match):
    p = match.controlled
    clear_field(match)
    p.pos = Vector2(100, 100)
    step(match, 1.0, Controls(move=Vector2(1, 0)))
    free_distance = p.pos.x - 100
    p.pos, p.vel = Vector2(100, 100), Vector2()
    give_ball(match, p)
    step(match, 1.0, Controls(move=Vector2(1, 0)))
    ball_distance = p.pos.x - 100
    assert ball_distance < free_distance * 0.95


def test_ball_sticks_to_the_player_while_running(match):
    p = match.controlled
    clear_field(match)
    p.pos = Vector2(100, 100)
    give_ball(match, p)
    step(match, 1.0, Controls(move=Vector2(0, 1)))
    assert match.carrier is p
    assert (match.ball.pos - p.pos).length() == pytest.approx(fb.CARRY_DIST, abs=0.01)


def test_ball_stays_in_front_of_the_direction_of_travel(match):
    p = match.controlled
    clear_field(match)
    p.pos = Vector2(150, 100)
    give_ball(match, p)
    step(match, 0.5, Controls(move=Vector2(-1, 0)))
    assert match.ball.pos.x < p.pos.x


def test_diagonal_movement_is_not_faster(match):
    p = match.controlled
    clear_field(match)
    p.pos = Vector2(100, 100)
    step(match, 1.0, Controls(move=Vector2(1, 1)))
    assert (p.pos - Vector2(100, 100)).length() < fb.SPEED_FREE * 1.05


def test_player_cannot_leave_the_pitch(match):
    p = match.controlled
    clear_field(match)
    step(match, 8.0, Controls(move=Vector2(-1, -1)))
    assert fb.PITCH.left <= p.pos.x and fb.PITCH.top <= p.pos.y


# ---------------------------------------------------------------- Schiessen und Passen


def test_shoot_kicks_in_facing_direction_at_shot_speed(match):
    p = match.controlled
    clear_field(match)
    p.pos, p.facing = Vector2(100, 100), Vector2(0, 1)
    give_ball(match, p)
    match.update(fb.STEP, Controls(shoot_pressed=True, shoot_held=True))
    assert match.carrier is None
    direction = match.ball.vel.normalize()
    assert direction.y > 0.99
    assert match.ball.speed == pytest.approx(fb.SHOOT_SPEED, rel=0.05)


def test_pass_is_slower_than_shot(match):
    p = match.controlled
    clear_field(match)
    p.pos, p.facing = Vector2(100, 100), Vector2(1, 0)
    give_ball(match, p)
    match.update(fb.STEP, Controls(pass_pressed=True, pass_held=True))
    assert match.carrier is None
    assert match.ball.speed == pytest.approx(fb.PASS_SPEED, rel=0.05) and fb.PASS_SPEED < fb.SHOOT_SPEED


def test_kick_without_ball_does_nothing(match):
    clear_field(match)
    match.controlled.pos = Vector2(100, 100)
    match.ball.pos = Vector2(300, 150)
    step(match, 0.3, Controls(shoot_pressed=True))
    assert match.ball.speed == 0


def test_press_slightly_before_getting_the_ball_still_counts(match):
    p = match.controlled
    clear_field(match)
    p.pos, p.facing = Vector2(100, 100), Vector2(1, 0)
    match.ball.pos = p.pos + Vector2(12, 0)  # Ball rollt langsam auf den Spieler zu, er ist in etwa 0,1 s da
    match.ball.vel = Vector2(-60, 0)
    match.update(fb.STEP, Controls(shoot_pressed=True))
    step(match, 0.3)
    assert match.ball.speed > 100  # nach der Annahme wurde sofort geschossen


def test_shooter_cannot_pick_the_ball_up_again_immediately(match):
    p = match.controlled
    clear_field(match)
    p.pos, p.facing = Vector2(100, 100), Vector2(1, 0)
    give_ball(match, p)
    match.update(fb.STEP, Controls(pass_pressed=True))
    step(match, 0.1)
    assert match.carrier is None


def test_ball_slows_down_and_stops(match):
    clear_field(match)
    match.controlled.pos = Vector2(40, 40)
    match.ball.pos, match.ball.vel = Vector2(150, 120), Vector2(100, 0)
    step(match, 1.0)
    assert 0 < match.ball.speed < 60
    step(match, 12.0)
    assert match.ball.speed == 0


def test_pass_reaches_teammate_who_takes_over_control(match):
    clear_field(match)
    passer = match.controlled
    mate = match.players_of(fb.BLUE, field_only=True)[1]
    passer.pos, passer.facing = Vector2(100, 120), Vector2(1, 0)
    mate.pos = Vector2(180, 120)
    give_ball(match, passer)
    match.update(fb.STEP, Controls(pass_pressed=True))
    step(match, 1.5)
    assert match.carrier is mate and match.controlled is mate


# ---------------------------------------------------------------- Kurve


def curved_shot(hold, stick):
    """Schuss nach rechts, danach wird der Stick seitlich gehalten. Gibt die Ballrichtung nach einer Weile zurück."""
    m = play_match()
    clear_field(m)
    p = m.controlled
    p.pos, p.facing = Vector2(60, 120), Vector2(1, 0)
    give_ball(m, p)
    m.update(fb.STEP, Controls(shoot_pressed=True, shoot_held=True))
    step(m, 0.5, Controls(move=stick, shoot_held=hold))
    return m.ball.vel


def test_holding_shoot_and_steering_down_bends_the_ball_down():
    vel = curved_shot(hold=True, stick=Vector2(0, 1))
    assert vel.y > 20 and vel.x > 0


def test_steering_up_bends_the_ball_up():
    vel = curved_shot(hold=True, stick=Vector2(0, -1))
    assert vel.y < -20


def test_no_curve_when_the_shoot_button_is_released():
    vel = curved_shot(hold=False, stick=Vector2(0, 1))
    assert abs(vel.y) < 1e-6


def test_no_curve_without_sideways_steering():
    vel = curved_shot(hold=True, stick=Vector2(1, 0))  # Stick in Flugrichtung: keine Kurve
    assert abs(vel.y) < 1e-6


def test_curve_keeps_the_speed_apart_from_normal_friction():
    straight = curved_shot(hold=False, stick=Vector2(0, 1))
    curved = curved_shot(hold=True, stick=Vector2(0, 1))
    assert curved.length() == pytest.approx(straight.length(), rel=0.01)


def test_curve_ends_after_its_time_window():
    m = play_match()
    clear_field(m)
    p = m.controlled
    p.pos, p.facing = Vector2(60, 120), Vector2(1, 0)
    give_ball(m, p)
    m.update(fb.STEP, Controls(shoot_pressed=True, shoot_held=True))
    step(m, fb.CURVE_TIME + 0.3, Controls(move=Vector2(0, 1), shoot_held=True))
    angle_before = m.ball.vel.angle_to(Vector2(1, 0))
    step(m, 0.2, Controls(move=Vector2(0, 1), shoot_held=True))
    assert m.ball.vel.angle_to(Vector2(1, 0)) == pytest.approx(angle_before, abs=0.5)


def test_pass_can_be_curved_with_the_pass_button():
    m = play_match()
    clear_field(m)
    p = m.controlled
    p.pos, p.facing = Vector2(60, 120), Vector2(1, 0)
    give_ball(m, p)
    m.update(fb.STEP, Controls(pass_pressed=True, pass_held=True))
    step(m, 0.4, Controls(move=Vector2(0, 1), pass_held=True))
    assert m.ball.vel.y > 10


def test_kicker_stays_controlled_while_bending_the_ball():
    m = play_match()
    clear_field(m)
    p = m.controlled
    p.pos, p.facing = Vector2(150, 120), Vector2(1, 0)
    other = m.players_of(fb.BLUE, field_only=True)[1]
    give_ball(m, p)
    m.update(fb.STEP, Controls(shoot_pressed=True, shoot_held=True))
    other.pos = m.ball.pos + Vector2(30, 0)  # ein Mitspieler ist plötzlich näher am Ball
    step(m, 0.2, Controls(move=Vector2(0, 1), shoot_held=True))
    assert m.controlled is p


# ---------------------------------------------------------------- Tore und Linien


def test_ball_into_the_right_goal_scores_for_blue(match):
    clear_field(match)
    match.controlled.pos = Vector2(40, 40)
    match.ball.pos, match.ball.vel = Vector2(fb.PITCH.right - 10, fb.PITCH.centery), Vector2(150, 0)
    step(match, 0.3)
    assert match.score == [1, 0] and match.state == 'goal' and match.last_scorer == fb.BLUE


def test_ball_into_the_left_goal_scores_for_red(match):
    clear_field(match)
    match.controlled.pos = Vector2(100, 40)
    match.ball.pos, match.ball.vel = Vector2(fb.PITCH.left + 10, fb.PITCH.centery), Vector2(-150, 0)
    step(match, 0.3)
    assert match.score == [0, 1] and match.last_scorer == fb.RED


def test_ball_beside_the_goal_bounces_back(match):
    clear_field(match)
    match.controlled.pos = Vector2(100, 40)
    match.ball.pos, match.ball.vel = Vector2(fb.PITCH.right - 10, fb.GOAL_TOP - 15), Vector2(150, 0)
    step(match, 0.3)
    assert match.score == [0, 0] and match.ball.vel.x < 0


def test_ball_bounces_off_the_sidelines_and_stays_inside(match):
    clear_field(match)
    match.controlled.pos = Vector2(40, 40)
    match.ball.pos, match.ball.vel = Vector2(200, fb.PITCH.top + 5), Vector2(0, -120)
    step(match, 0.5)
    assert match.ball.vel.y > 0 and match.ball.pos.y >= fb.PITCH.top


def test_after_a_goal_the_conceding_team_kicks_off(match):
    clear_field(match)
    match.controlled.pos = Vector2(40, 40)
    match.ball.pos, match.ball.vel = Vector2(fb.PITCH.right - 10, fb.PITCH.centery), Vector2(150, 0)
    step(match, fb.GOAL_PAUSE + 0.6)
    assert match.state == 'kickoff'
    assert match.carrier.team == fb.RED and match.carrier.index == 4
    assert match.ball.pos.distance_to(Vector2(fb.PITCH.center)) < 12
    assert match.controlled.team == fb.BLUE and not match.controlled.keeper


def test_score_text_and_result(match):
    match.score = [2, 1]
    assert match.result_text() == 'Blau gewinnt 2:1'
    match.score = [0, 3]
    assert match.result_text() == 'Rot gewinnt 3:0'
    match.score = [1, 1]
    assert match.result_text() == 'Unentschieden 1:1'


# ---------------------------------------------------------------- Ballannahme und Zweikampf


def test_player_picks_up_a_slow_ball_nearby(match):
    clear_field(match)
    p = match.controlled
    p.pos = Vector2(100, 100)
    match.ball.pos = p.pos + Vector2(5, 0)
    step(match, 0.1)
    assert match.carrier is p


def shot_past_player(rng, offset):
    """Ein Rot steht bei (200,100), ein harter Schuss fliegt im Abstand offset an ihm vorbei."""
    m = play_match(rng)
    clear_field(m)
    p = m.players_of(fb.RED, field_only=True)[0]
    p.pos = Vector2(200, 100)
    m.controlled.pos = Vector2(40, 40)
    m.ball.pos, m.ball.vel = Vector2(180, 100 + offset), Vector2(fb.SHOOT_SPEED, 0)
    m.ball.last_kicker = m.controlled
    step(m, 0.2)
    return m, p


def test_fast_shot_straight_at_a_field_player_can_be_deflected_not_caught():
    m, p = shot_past_player(AlwaysRandom(), 0)
    assert m.carrier is None and m.ball.speed < fb.SHOOT_SPEED * 0.5 and m.ball.last_kicker is p


def test_fast_shot_straight_at_a_field_player_can_also_get_through():
    m, p = shot_past_player(NoRandom(), 0)
    assert m.carrier is None and m.ball.speed > fb.SHOOT_SPEED * 0.8 and m.ball.pos.x > 210


def test_fast_shot_passing_beside_a_field_player_is_not_touched():
    m, p = shot_past_player(AlwaysRandom(), 6)  # 6 Pixel daneben: für harte Schüsse ist das vorbei
    assert m.carrier is None and m.ball.speed > fb.SHOOT_SPEED * 0.7 and m.ball.last_kicker is not p


def test_a_shot_can_only_be_touched_once_by_the_same_player():
    m, p = shot_past_player(AlwaysRandom(), 0)
    assert p in m.ball.tested


def test_pass_speed_ball_is_still_taken_over_easily_nearby():
    m = play_match(NoRandom())
    clear_field(m)
    p = m.players_of(fb.BLUE, field_only=True)[1]
    p.pos = Vector2(200, 100)
    m.controlled = p
    m.ball.pos, m.ball.vel = Vector2(190, 103), Vector2(fb.PASS_SPEED, 0)
    m.ball.last_kicker = m.players_of(fb.BLUE, field_only=True)[2]
    step(m, 0.15)
    assert m.carrier is p


def test_keeper_catches_a_slow_ball(match):
    clear_field(match)
    keeper = match.players_of(fb.RED)[0]
    keeper.pos = Vector2(fb.PITCH.right - 10, fb.PITCH.centery)
    match.controlled.pos = Vector2(40, 40)
    match.ball.pos, match.ball.vel = keeper.pos - Vector2(20, 0), Vector2(60, 0)
    step(match, 0.6)
    assert match.carrier is keeper


def test_keeper_cannot_be_tackled(match):
    clear_field(match)
    keeper = match.players_of(fb.BLUE)[0]
    opp = match.players_of(fb.RED, field_only=True)[0]
    keeper.pos = Vector2(fb.PITCH.left + 10, fb.PITCH.centery)
    opp.pos = keeper.pos + Vector2(3, 0)
    match.controlled = match.players_of(fb.BLUE, field_only=True)[0]
    match.carrier = keeper
    step(match, 0.2)
    assert match.carrier is keeper


def keeper_with_ball(match, team=fb.RED):
    """Ein Torwart hält den Ball, sonst steht niemand im Weg. Gibt (Torwart, gesteuerter Blauer) zurück."""
    clear_field(match)
    keeper = match.players_of(team)[0]
    keeper.pos = Vector2(fb.PITCH.right - 10, fb.PITCH.centery)
    match.carrier = keeper
    match.ball.pos = keeper.pos + keeper.facing * fb.CARRY_DIST
    return keeper, match.controlled


def test_opponents_cannot_run_into_the_keeper_zone(match):
    keeper, human = keeper_with_ball(match)
    human.pos = Vector2(keeper.pos.x - 120, keeper.pos.y)
    for _ in range(round(0.95 / fb.STEP)):  # so lange hält der Torwart den Ball (danach spielt er ihn ab)
        match.update(fb.STEP, Controls(move=Vector2(1, 0)))
        assert (human.pos - keeper.pos).length() >= fb.KEEPER_SPACE - 1
    assert match.carrier is keeper


def test_zone_pushes_a_player_out_gradually(match):
    keeper, human = keeper_with_ball(match)
    human.pos = keeper.pos - Vector2(10, 0)
    match.update(fb.STEP)
    moved = (human.pos - keeper.pos).length()
    assert 10 < moved <= 10 + fb.KEEPER_PUSH * fb.STEP + 0.5  # nicht sofort herausgesprungen
    step(match, 0.5)
    assert (human.pos - keeper.pos).length() >= fb.KEEPER_SPACE - 1


def test_player_behind_the_keeper_at_the_goal_line_is_still_pushed_out(match):
    keeper, human = keeper_with_ball(match)
    human.pos = Vector2(fb.PITCH.right - 4, keeper.pos.y + 3)  # zwischen Torwart und Torlinie
    step(match, 1.0)
    assert (human.pos - keeper.pos).length() >= fb.KEEPER_SPACE - 1
    assert fb.PITCH.left <= human.pos.x <= fb.PITCH.right


def test_computer_opponents_keep_their_distance_too(match):
    clear_field(match, frozen=False)
    keeper = match.players_of(fb.RED)[0]
    keeper.pos = Vector2(fb.PITCH.right - 10, fb.PITCH.centery)
    match.controlled.pos = Vector2(40, 40)
    match.carrier = keeper
    for p in match.players_of(fb.BLUE, field_only=True):
        p.pos = keeper.pos - Vector2(15, 5)
    step(match, 0.5)  # in dieser Zeit werden sie aus der Zone geschoben
    for _ in range(round(0.4 / fb.STEP)):  # danach bleiben sie draussen, bis der Torwart nach einer Sekunde abwirft
        match.update(fb.STEP)
        for p in match.players_of(fb.BLUE):
            assert (p.pos - keeper.pos).length() >= fb.KEEPER_SPACE - 1 or p is match.controlled


def test_own_teammates_may_stand_next_to_their_keeper(match):
    keeper, _ = keeper_with_ball(match)
    mate = match.players_of(fb.RED, field_only=True)[0]
    mate.pos = keeper.pos - Vector2(12, 0)
    step(match, 0.5)
    assert (mate.pos - keeper.pos).length() < fb.KEEPER_SPACE


def test_zone_is_gone_when_the_keeper_has_thrown_the_ball():
    m = play_match(random.Random(2))
    clear_field(m, frozen=False)
    keeper = m.players_of(fb.RED)[0]
    keeper.pos = Vector2(fb.PITCH.right - 10, fb.PITCH.centery)
    human = m.controlled
    human.pos = Vector2(fb.PITCH.right - 100, fb.PITCH.centery)
    m.carrier = keeper
    step(m, 1.3)  # der Torwart hat abgeworfen
    assert m.carrier is not keeper
    human.pos = keeper.pos - Vector2(20, 0)
    m.keep_distance_from_keeper(fb.STEP)
    assert (human.pos - keeper.pos).length() < fb.KEEPER_SPACE


def test_keeper_cannot_lose_the_ball_to_the_controlled_player_even_with_luck():
    m = play_match(AlwaysRandom())  # jeder Zweikampf würde gelingen
    keeper, human = keeper_with_ball(m)
    human.pos = Vector2(fb.PITCH.right - 30, keeper.pos.y)
    human.facing = Vector2(1, 0)
    step(m, 0.9, Controls(move=Vector2(1, 0)))
    assert m.carrier is keeper


def test_tackle_takes_the_ball_when_it_succeeds():
    m = play_match(AlwaysRandom())
    clear_field(m)
    p = m.controlled
    opp = m.players_of(fb.RED, field_only=True)[0]
    p.pos, opp.pos = Vector2(150, 120), Vector2(153, 120)
    opp.commit = 0.5  # er setzt zum Zweikampf an
    give_ball(m, p)
    m.resolve_possession()
    assert m.carrier is opp


def test_tackle_fails_when_unlucky_and_has_a_cooldown():
    m = play_match(NoRandom())
    clear_field(m)
    p = m.controlled
    opp = m.players_of(fb.RED, field_only=True)[0]
    p.pos, opp.pos = Vector2(150, 120), Vector2(153, 120)
    opp.commit = 0.5
    give_ball(m, p)
    m.resolve_possession()
    assert m.carrier is p and opp.tackle_cd >= fb.AI_TACKLE_COOLDOWN and opp.commit == 0


def test_computer_player_does_not_tackle_without_committing():
    m = play_match(AlwaysRandom())
    clear_field(m)
    p = m.controlled
    opp = m.players_of(fb.RED, field_only=True)[0]
    p.pos, opp.pos = Vector2(150, 120), Vector2(153, 120)
    give_ball(m, p)
    m.resolve_possession()
    assert m.carrier is p


def test_freshly_received_ball_is_protected_from_computer_tackles():
    m = play_match(AlwaysRandom())
    clear_field(m)
    p = m.controlled
    opp = m.players_of(fb.RED, field_only=True)[0]
    p.pos, opp.pos = Vector2(150, 120), Vector2(153, 120)
    opp.commit = 0.5
    m.claim(p)
    assert p.protect == fb.PROTECT_TIME
    m.resolve_possession()
    assert m.carrier is p
    p.protect = 0.0
    m.resolve_possession()
    assert m.carrier is opp


def test_your_own_tackles_need_no_commitment():
    m = play_match(AlwaysRandom())
    clear_field(m)
    human = m.controlled
    red = m.players_of(fb.RED, field_only=True)[0]
    human.pos, red.pos = Vector2(150, 120), Vector2(153, 120)
    m.carrier = red
    m.resolve_possession()
    assert m.carrier is human


def test_only_the_first_defender_presses_and_keeps_a_distance():
    m = play_match(NoRandom())
    clear_field(m, frozen=False)
    carrier = m.controlled
    carrier.pos = Vector2(300, 140)
    give_ball(m, carrier)
    reds = m.players_of(fb.RED, field_only=True)
    for r, (x, y) in zip(reds, [(340, 130), (350, 150), (370, 80), (370, 200)]):
        r.pos = Vector2(x, y)
    m.update_chasers()
    first, second = m.chasers[fb.RED]
    assert first is reds[0]
    d1 = (m.ai_target(first) - carrier.pos).length()
    d2 = (m.ai_target(second) - carrier.pos).length()
    assert d1 == pytest.approx(fb.PRESS_DIST, abs=0.5) and d2 > d1 + 10
    others = [r for r in reds if r not in (first, second)]
    assert all((m.ai_target(r) - carrier.pos).length() > 40 for r in others)


def test_committed_defender_goes_straight_at_the_ball_carrier():
    m = play_match(NoRandom())
    clear_field(m, frozen=False)
    carrier = m.controlled
    carrier.pos = Vector2(200, 120)
    give_ball(m, carrier)
    red = m.players_of(fb.RED, field_only=True)[0]
    red.pos = Vector2(230, 120)
    m.update_chasers()
    red.commit = 0.5
    assert (m.ai_target(red) - carrier.pos).length() < 2


def test_computer_decides_with_a_reaction_delay():
    m = play_match(NoRandom())
    clear_field(m, frozen=False)
    carrier = m.controlled
    carrier.pos = Vector2(200, 120)
    give_ball(m, carrier)
    red = m.players_of(fb.RED, field_only=True)[0]
    red.pos = Vector2(260, 120)
    m.update_chasers()
    m.ai_velocity(red, fb.STEP)
    first_plan = Vector2(red.plan)
    carrier.pos = Vector2(200, 60)  # der Ballführer wechselt blitzschnell die Seite
    m.ball.pos = carrier.pos + Vector2(6, 0)
    m.ai_velocity(red, fb.STEP)
    assert red.plan == first_plan  # das alte Ziel gilt noch, bis die Reaktionszeit um ist


def test_attackers_run_ahead_of_the_ball_and_stay_wide():
    m = play_match(NoRandom())
    clear_field(m, frozen=False)
    carrier = m.players_of(fb.RED, field_only=True)[1]
    carrier.pos = Vector2(240, 120)
    m.carrier = carrier
    m.controlled.pos = Vector2(40, 40)
    reds = m.players_of(fb.RED, field_only=True)
    forward = next(r for r in reds if r.index == 4)
    wings = [r for r in reds if r.index in (2, 3)]
    mid = next(r for r in reds if r.index == 1)
    for r in reds:
        if r is not carrier:
            r.pos = Vector2(260, 100)
    d = fb.attack_dir(fb.RED)
    carrier.index = 1
    mid.index = 3 if mid is not carrier else mid.index
    f_target = m.support_target(forward, carrier, m.home_position(forward))
    assert (f_target.x - carrier.pos.x) * d > 20  # in die Tiefe
    ys = sorted(m.support_target(w, carrier, m.home_position(w)).y for w in wings if w is not carrier)
    assert ys and (ys[0] < fb.PITCH.top + 0.25 * fb.PITCH.h or ys[-1] > fb.PITCH.bottom - 0.25 * fb.PITCH.h)


def test_computer_passes_have_an_error_and_are_not_always_perfect():
    angles = set()
    for seed in range(12):
        m = play_match(random.Random(seed))
        clear_field(m)
        p = m.players_of(fb.RED, field_only=True)[1]
        mate = m.players_of(fb.RED, field_only=True)[2]
        p.pos, p.facing = Vector2(200, 120), Vector2(1, 0)
        mate.pos = Vector2(120, 120)
        m.controlled = m.players_of(fb.BLUE, field_only=True)[0]
        give_ball(m, p)
        assert m.ai_pass(p, [])
        error = (m.ball.vel.angle_to(Vector2(-1, 0)) + 180) % 360 - 180
        angles.add(round(error, 1))
        assert abs(error) <= fb.AI_PASS_ERROR + 0.5
    assert len(angles) > 6


def test_pressed_computer_player_sometimes_loses_the_ball():
    lost = 0
    for seed in range(20):
        m = play_match(random.Random(seed))
        clear_field(m, frozen=False)
        p = m.players_of(fb.RED, field_only=True)[1]
        m.controlled = m.players_of(fb.BLUE, field_only=True)[0]
        m.controlled.pos = Vector2(40, 40)
        p.pos, p.facing = Vector2(200, 120), Vector2(-1, 0)
        opp = m.players_of(fb.BLUE, field_only=True)[1]
        opp.pos = Vector2(190, 120)
        give_ball(m, p)
        p.think = 99.0
        for _ in range(60 * 4):
            opp.pos = p.pos - Vector2(8, 0)
            p.vel = Vector2()
            m.carrier_velocity(p, fb.STEP, 40)
            if m.carrier is not p:
                lost += 1
                break
    assert 3 <= lost <= 20


def test_control_switches_to_the_blue_player_nearest_to_the_ball(match):
    clear_field(match)
    blues = match.players_of(fb.BLUE, field_only=True)
    far, near = blues[0], blues[1]
    far.pos, near.pos = Vector2(40, 40), Vector2(200, 120)
    match.controlled = far
    match.ball.pos = Vector2(210, 120)
    step(match, 0.2)
    assert match.controlled is near


def test_keeper_is_only_controlled_while_he_holds_the_ball(match):
    clear_field(match)
    keeper = match.players_of(fb.BLUE)[0]
    keeper.pos = Vector2(fb.PITCH.left + 8, fb.PITCH.centery)
    match.ball.pos = keeper.pos + Vector2(3, 0)
    step(match, 0.2)
    assert match.carrier is keeper and match.controlled is keeper
    match.kick(keeper, Vector2(1, 0), fb.PASS_SPEED)
    step(match, 0.2)
    assert not match.controlled.keeper


def charged_lob(hold, stick=(1, 0)):
    """Dein Torwart hält den Ball, Schuss wird hold Sekunden gehalten und dann losgelassen."""
    stick = Vector2(stick)
    m = play_match()
    clear_field(m)
    keeper = m.players_of(fb.BLUE)[0]
    keeper.pos = Vector2(fb.PITCH.left + 12, fb.PITCH.centery)
    give_ball(m, keeper)
    m.update(fb.STEP, Controls(move=stick, shoot_pressed=True, shoot_held=True))
    step(m, hold, Controls(move=stick, shoot_held=True))
    m.update(fb.STEP, Controls(move=stick))
    return m, keeper


def test_keeper_kick_is_a_high_ball_nobody_can_catch_in_the_air():
    m, keeper = charged_lob(0.6)
    assert m.ball.airborne and m.carrier is None
    opp = m.players_of(fb.RED, field_only=True)[0]
    for _ in range(20):
        opp.pos = Vector2(m.ball.pos)  # ein Gegner steht genau unter dem Ball
        m.update(fb.STEP)
        assert m.carrier is None or not m.ball.airborne


def test_keeper_kick_lands_and_can_then_be_taken():
    m, keeper = charged_lob(0.6)
    step(m, 2.5)
    assert not m.ball.airborne


def test_longer_charge_flies_further():
    short, _ = charged_lob(0.1)
    long, _ = charged_lob(1.0)
    for m in (short, long):
        while m.ball.airborne:
            m.update(fb.STEP)
    assert long.ball.pos.x - short.ball.pos.x > 100


def test_keeper_kick_direction_follows_the_stick():
    m, _ = charged_lob(0.6, stick=Vector2(0, 1))
    while m.ball.airborne:
        m.update(fb.STEP)
    assert m.ball.pos.y > fb.PITCH.centery + 30


def test_high_ball_goes_over_the_goal_when_it_is_still_high():
    m = play_match()
    clear_field(m)
    m.controlled.pos = Vector2(40, 40)
    m.ball.pos, m.ball.vel = Vector2(fb.PITCH.right - 12, fb.PITCH.centery), Vector2(120, 0)
    m.ball.z, m.ball.vz, m.ball.g = 30.0, 0.0, 0.0
    step(m, 0.3)
    assert m.score == [0, 0]


def test_computer_keeper_also_kicks_high_balls():
    m = play_match(random.Random(2))
    clear_field(m, frozen=False)
    keeper = m.players_of(fb.RED)[0]
    keeper.pos = Vector2(fb.PITCH.right - 8, fb.PITCH.centery)
    m.controlled.pos = Vector2(40, 40)
    m.carrier = keeper
    seen = False
    for _ in range(round(1.5 / fb.STEP)):
        m.update(fb.STEP)
        seen = seen or m.ball.airborne
    assert seen


def test_shot_goes_where_the_stick_points_while_the_player_keeps_running(match):
    p = match.controlled
    clear_field(match)
    p.pos, p.facing = Vector2(100, 100), Vector2(1, 0)
    give_ball(match, p)
    match.update(fb.STEP, Controls(move=Vector2(0, 1), shoot_pressed=True, shoot_held=True))
    assert match.ball.vel.y > 200 and abs(match.ball.vel.x) < 1
    step(match, 0.3, Controls(move=Vector2(0, 1), shoot_held=True))
    assert p.pos.y > 100 + 8  # der Spieler läuft weiter


def test_keeper_auto_distributes_after_holding_too_long():
    m = play_match(NoRandom())
    clear_field(m)
    keeper = m.players_of(fb.BLUE)[0]
    keeper.pos = Vector2(fb.PITCH.left + 12, fb.PITCH.centery)
    give_ball(m, keeper)
    step(m, fb.KEEPER_HOLD_MAX + 0.5, Controls())
    assert m.carrier is not keeper


# ---------------------------------------------------------------- Spielzeit und Computer


def test_match_ends_when_the_time_is_up():
    m = fb.Match(NoRandom(), seconds=2)
    step(m, 4.0)
    assert m.state == 'over' and m.time_left == 0
    before = list(m.score)
    step(m, 1.0)
    assert m.score == before


def test_clock_text():
    m = fb.Match(NoRandom(), seconds=125)
    assert m.clock_text() == '2:05'
    m.time_left = 59.2
    assert m.clock_text() == '1:00'


def test_computer_plays_a_whole_match_without_errors_and_stays_on_the_pitch():
    m = fb.Match(random.Random(7), seconds=60)
    controls = Controls(move=Vector2(0.5, 0.2))
    for _ in range(60 * 200):  # Anstoss- und Torpausen zählen nicht zur Spielzeit
        if m.state == 'over':
            break
        m.update(fb.STEP, controls)
        for p in m.players:
            assert fb.PITCH.left <= p.pos.x <= fb.PITCH.right and fb.PITCH.top <= p.pos.y <= fb.PITCH.bottom
        assert fb.PITCH.left - fb.GOAL_DEPTH - 1 <= m.ball.pos.x <= fb.PITCH.right + fb.GOAL_DEPTH + 1
        assert fb.PITCH.top - 1 <= m.ball.pos.y <= fb.PITCH.bottom + 1
    assert m.state == 'over'


def test_computer_teams_score_and_shoot():
    """Wenn niemand die Spieler steuert, fallen in einem Spiel Tore (die Computerspieler greifen wirklich an)."""
    class AllComputer(fb.Match):
        def update_controlled(self, dt):
            self.controlled = None

        def handle_human_kick(self, dt, controls):
            pass

    goals = 0
    for seed in range(3):
        m = AllComputer(random.Random(seed), seconds=120)
        for _ in range(60 * 150):
            m.update(fb.STEP)
        goals += sum(m.score)
    assert goals >= 1


def test_keeper_catches_and_passes_the_ball_back_into_play():
    m = play_match(random.Random(2))
    clear_field(m, frozen=False)
    keeper = m.players_of(fb.RED)[0]
    keeper.pos = Vector2(fb.PITCH.right - 8, fb.PITCH.centery)
    mate = m.players_of(fb.RED, field_only=True)[0]
    mate.pos = Vector2(fb.PITCH.right - 120, fb.PITCH.centery)
    m.controlled.pos = Vector2(40, 40)
    m.carrier = keeper
    step(m, 1.3)
    assert m.carrier is None and m.ball.speed > 50 and m.ball.last_kicker is keeper


# ---------------------------------------------------------------- Eingabe


def key_event(key):
    return pygame.event.Event(pygame.KEYDOWN, key=key)


@pytest.fixture
def inp(app):
    return fb.Input()


def test_input_maps_shoot_and_pass_keys_once(inp):
    inp.handle_event(key_event(pygame.K_x))
    inp.handle_event(key_event(pygame.K_c))
    first = inp.read()
    assert first.shoot_pressed and first.pass_pressed
    second = inp.read()
    assert not second.shoot_pressed and not second.pass_pressed  # nur für genau einen Aufruf


@pytest.mark.parametrize("key,field", [(pygame.K_SPACE, "shoot_pressed"), (pygame.K_j, "shoot_pressed"), (pygame.K_k, "pass_pressed")])
def test_input_alternative_keys(inp, key, field):
    inp.handle_event(key_event(key))
    assert getattr(inp.read(), field)


def test_input_gamepad_buttons(inp):
    inp.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=1))
    inp.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=0))
    controls = inp.read()
    assert controls.shoot_pressed and controls.pass_pressed


def test_input_without_keys_has_no_movement(inp):
    controls = inp.read()
    assert controls.move == Vector2() and not controls.shoot_held


# ---------------------------------------------------------------- Fenster


@pytest.fixture
def app():
    application = fb.FussballApp(scale=2, seed=1)
    yield application
    pygame.quit()


def test_app_draws_menu_match_goal_and_final_whistle(app):
    app.draw()
    app.new_match()
    app.draw()
    app.paused = True
    app.draw()
    app.paused = False
    app.match.state = 'goal'
    app.match.last_scorer = fb.RED
    app.draw()
    app.match.state = 'over'
    app.draw()


def test_app_enter_starts_a_match_and_p_pauses(app):
    assert app.mode == 'menu'
    app.handle_event(key_event(pygame.K_RETURN))
    assert app.mode == 'play' and app.match is not None
    app.handle_event(key_event(pygame.K_p))
    assert app.paused
    app.handle_event(key_event(pygame.K_p))
    assert not app.paused


def test_app_enter_during_the_match_does_not_restart_it(app):
    app.new_match()
    match = app.match
    app.handle_event(key_event(pygame.K_RETURN))
    assert app.match is match
    match.state = 'over'
    app.handle_event(key_event(pygame.K_RETURN))
    assert app.match is not match and app.match.state == 'kickoff'


def test_app_escape_quits(app):
    app.handle_event(key_event(pygame.K_ESCAPE))
    assert not app.running


def test_app_step_advances_the_match_in_fixed_steps(app):
    app.new_match()
    app.step(0.05)  # ein Bild dauert höchstens 0,05 s Spielzeit, auch wenn der Computer einmal hängt
    assert app.match.state == 'kickoff' and app.match.timer < fb.KICKOFF_PAUSE
    for _ in range(25):
        app.step(0.05)
    assert app.match.state == 'play'
    app.step(5.0)  # ein langer Hänger wird auf 0,05 s begrenzt
    assert app.match.time_left > fb.MATCH_SECONDS - 0.2


def test_paused_game_does_not_advance(app):
    app.new_match()
    app.paused = True
    app.step(1.0)
    assert app.match.timer == fb.KICKOFF_PAUSE


def test_choose_scale_fits_the_screen(app):
    assert 1 <= fb.choose_scale() <= 6
