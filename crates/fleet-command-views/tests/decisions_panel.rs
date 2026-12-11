use fleet_command_core::decisioncustody::{Exc, Order, State, Tier};
use fleet_command_views::decisions::{panel, PANEL_ID};
use fleet_command_views::Tone;

fn exc(topic: i64, submitted: bool) -> Exc {
    Exc { topic: topic, ver: 0, submitted: submitted }
}

fn empty() -> State {
    State { cos: None, caretaker: None, worker: None, orders: Vec::new() }
}

#[test]
fn empty_state_is_one_calm_line() {
    let p = panel(&empty());
    assert_eq!(p.id, PANEL_ID);
    assert_eq!(p.title, "Decisions");
    assert_eq!(p.lines.len(), 1);
    assert_eq!(p.lines[0].tone, Tone::Calm);
    assert_eq!(p.lines[0].text, "nothing here yet");
}

#[test]
fn typical_state_has_one_tone_per_tier() {
    let mut s = empty();
    s.cos = Some(exc(1, true));
    s.caretaker = Some(exc(2, false));
    s.worker = Some(exc(3, false));
    s.orders = vec![Order { tier: Tier::Worker, topic: 9 }];
    let p = panel(&s);
    assert_eq!(p.lines.len(), 4);
    assert_eq!(p.lines[0].tone, Tone::Alert);
    assert_eq!(p.lines[1].tone, Tone::Warn);
    assert_eq!(p.lines[2].tone, Tone::Calm);
    assert_eq!(p.lines[3].tone, Tone::Done);
}

#[test]
fn only_the_owner_slot_is_alert() {
    let mut s = empty();
    s.worker = Some(exc(3, true));
    s.caretaker = Some(exc(2, true));
    let p = panel(&s);
    for line in p.lines.iter() {
        assert!(line.tone != Tone::Alert);
    }
}

#[test]
fn many_orders_are_cut_at_twelve_lines() {
    let mut s = empty();
    s.cos = Some(exc(1, false));
    for n in 0..12 {
        s.orders.push(Order { tier: Tier::Cos, topic: n });
    }
    let p = panel(&s);
    assert_eq!(p.lines.len(), 12);
    assert_eq!(p.lines[11].tone, Tone::Info);
    assert_eq!(p.lines[11].text, "+2 more");
}

#[test]
fn exactly_twelve_lines_are_not_cut() {
    let mut s = empty();
    for n in 0..12 {
        s.orders.push(Order { tier: Tier::Worker, topic: n });
    }
    let p = panel(&s);
    assert_eq!(p.lines.len(), 12);
    assert_eq!(p.lines[11].text, "resolved: topic 11 at worker");
}

#[test]
fn same_input_twice_renders_the_same() {
    let mut s = empty();
    s.cos = Some(exc(1, true));
    assert_eq!(panel(&s).render_text(), panel(&s).render_text());
}

#[test]
fn golden_empty() {
    assert_eq!(panel(&empty()).render_text(), "== Decisions ==\n   nothing here yet\n");
}

#[test]
fn golden_typical() {
    let mut s = empty();
    s.cos = Some(exc(1, true));
    s.caretaker = Some(exc(2, false));
    s.orders = vec![Order { tier: Tier::Worker, topic: 9 }];
    let want = "== Decisions ==\n!! waiting on you: topic 1 (answer ready)\n!  escalated to caretaker: topic 2 (open)\nok resolved: topic 9 at worker\n";
    assert_eq!(panel(&s).render_text(), want);
}
