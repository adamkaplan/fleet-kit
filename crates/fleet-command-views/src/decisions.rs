//! Decisions view: which tier holds which exception and what waits on the owner.
//! Chief of staff slot: waits on the owner (Alert). Caretaker slot: escalated (Warn).
//! Worker slot: held lower down (Calm). Each standing order: resolved (Done).

use crate::{Panel, Tone};
use fleet_command_core::decisioncustody::{get_slot, Exc, State, Tier};

pub const PANEL_ID: &str = "decisions";

const MAX_LINES: usize = 12;

fn tier_name(t: Tier) -> &'static str {
    match t {
        Tier::Cos => "owner",
        Tier::Caretaker => "caretaker",
        Tier::Worker => "worker",
    }
}

fn describe(t: Tier, e: &Exc) -> String {
    let what = if e.submitted { "answer ready" } else { "open" };
    match t {
        Tier::Cos => format!("waiting on you: topic {} ({})", e.topic, what),
        Tier::Caretaker => format!("escalated to caretaker: topic {} ({})", e.topic, what),
        Tier::Worker => format!("held by worker: topic {} ({})", e.topic, what),
    }
}

fn tone_for(t: Tier) -> Tone {
    match t {
        Tier::Cos => Tone::Alert,
        Tier::Caretaker => Tone::Warn,
        Tier::Worker => Tone::Calm,
    }
}

pub fn panel(d: &fleet_command_core::decisioncustody::State) -> crate::Panel {
    let state: &State = d;
    let mut all: Vec<(Tone, String)> = Vec::new();
    let tiers = [Tier::Cos, Tier::Caretaker, Tier::Worker];
    for t in tiers.iter() {
        if let Some(e) = get_slot(state, *t) {
            all.push((tone_for(*t), describe(*t, &e)));
        }
    }
    for o in state.orders.iter() {
        all.push((Tone::Done, format!("resolved: topic {} at {}", o.topic, tier_name(o.tier))));
    }
    let mut p = Panel::new(PANEL_ID, "Decisions");
    if all.is_empty() {
        p.push(Tone::Calm, "nothing here yet");
        return p;
    }
    let total = all.len();
    let shown = if total > MAX_LINES { MAX_LINES - 1 } else { total };
    for (tone, text) in all.iter().take(shown) {
        p.push(*tone, text);
    }
    if total > shown {
        let rest = total.saturating_sub(shown);
        p.push(Tone::Info, &format!("+{} more", rest));
    }
    p
}
