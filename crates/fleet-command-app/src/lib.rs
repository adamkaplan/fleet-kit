//! Shared snapshot, panels and text rendering for the Fleet Command apps.
use fleet_command_core::completedledger;
use fleet_command_core::decisioncustody;
use fleet_command_core::dispatchqueue;
use fleet_command_core::fleetliveness;
use fleet_command_core::initiativelifecycle;
use fleet_command_core::initiativeprogress;
use fleet_command_core::scopedcosthread;

#[derive(Clone, Debug, PartialEq)]
pub struct Snapshot {
    pub life: initiativelifecycle::State,
    pub progress: initiativeprogress::State,
    pub queue: dispatchqueue::State,
    pub decisions: decisioncustody::State,
    pub liveness: fleetliveness::State,
    pub thread: scopedcosthread::State,
    pub ledger: completedledger::State,
}

pub fn demo_snapshot() -> Snapshot {
    Snapshot {
        life: initiativelifecycle::State {
            status: initiativelifecycle::Status::Active,
            rev: 3,
            note: 0,
            drafts: vec![initiativelifecycle::Draft { id: 1, approved: true }],
            queue: vec![101, 102],
            held: vec![],
            workers: vec![7],
            ledger: vec![100],
        },
        progress: initiativeprogress::State { filled: 2, verified: 2, blocked: false },
        queue: dispatchqueue::State {
            queue: vec![
                dispatchqueue::Item { cid: 101, prio: 1, target: dispatchqueue::Target::WebApp },
                dispatchqueue::Item { cid: 102, prio: 2, target: dispatchqueue::Target::ApiCore },
            ],
            seen: vec![101, 102],
        },
        decisions: decisioncustody::State {
            cos: Some(decisioncustody::Exc { topic: 5, ver: 1, submitted: true }),
            caretaker: None,
            worker: None,
            orders: vec![],
        },
        liveness: fleetliveness::State {
            rows: vec![
                fleetliveness::Row {
                    id: 7,
                    beat: fleetliveness::Beat::Fresh,
                    act: fleetliveness::Act::Busy,
                    owner: true,
                },
                fleetliveness::Row {
                    id: 8,
                    beat: fleetliveness::Beat::Stale,
                    act: fleetliveness::Act::Idle,
                    owner: false,
                },
            ],
            pill: fleetliveness::Sev::Silent,
        },
        thread: scopedcosthread::State {
            drafts: vec![scopedcosthread::Draft { id: 1, entity: 10, rev: 1, launched: false }],
        },
        ledger: completedledger::State {
            ledger: vec![
                completedledger::Entry { id: 90, repo: completedledger::Repo::WebApp, tick: 10 },
                completedledger::Entry { id: 91, repo: completedledger::Repo::ApiCore, tick: 12 },
            ],
            live: vec![],
        },
    }
}

pub fn panels(s: &Snapshot) -> Vec<fleet_command_views::Panel> {
    vec![
        fleet_command_views::overview::panel(&s.life, &s.progress),
        fleet_command_views::dispatch::panel(&s.queue),
        fleet_command_views::decisions::panel(&s.decisions),
        fleet_command_views::health::panel(&s.liveness),
        fleet_command_views::thread::panel(&s.thread, &s.ledger),
    ]
}

pub fn render_all(s: &Snapshot) -> String {
    let parts: Vec<String> = panels(s).iter().map(|p| p.render_text()).collect();
    parts.join("\n\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn panels_follow_panel_ids() {
        let ps = panels(&demo_snapshot());
        assert_eq!(ps.len(), fleet_command_views::PANEL_IDS.len());
        let mut i = 0;
        while i < ps.len() {
            assert_eq!(ps[i].id, fleet_command_views::PANEL_IDS[i]);
            i += 1;
        }
    }

    #[test]
    fn render_all_joins_with_blank_line() {
        let s = demo_snapshot();
        let text = render_all(&s);
        assert!(!text.is_empty());
        assert!(text.contains("\n\n"));
    }
}
