//! Pure shell model for the window: no GUI dependency.
use fleet_command_views::{Panel, Tone};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Command {
    Next,
    Prev,
    Select(usize),
    Quit,
}

pub struct Shell {
    pub panels: Vec<Panel>,
    pub selected: usize,
    pub error: Option<String>,
}

impl Shell {
    pub fn new(panels: Vec<Panel>) -> Shell {
        Shell { panels: panels, selected: 0, error: None }
    }

    pub fn select_next(&mut self) {
        let n = self.panels.len();
        if n == 0 {
            self.selected = 0;
        } else {
            self.selected = (self.selected + 1) % n;
        }
    }

    pub fn select_prev(&mut self) {
        let n = self.panels.len();
        if n == 0 {
            self.selected = 0;
        } else {
            self.selected = (self.selected + n - 1) % n;
        }
    }

    pub fn select_id(&mut self, id: &str) -> bool {
        let mut i = 0;
        while i < self.panels.len() {
            if self.panels[i].id == id {
                self.selected = i;
                return true;
            }
            i += 1;
        }
        false
    }

    pub fn current(&self) -> Option<&Panel> {
        self.panels.get(self.selected)
    }

    pub fn tab_labels(&self) -> Vec<String> {
        self.panels.iter().map(|p| p.title.clone()).collect()
    }

    pub fn apply(&mut self, c: Command) -> bool {
        match c {
            Command::Next => self.select_next(),
            Command::Prev => self.select_prev(),
            Command::Select(i) => {
                if i < self.panels.len() {
                    self.selected = i;
                }
            }
            Command::Quit => return false,
        }
        true
    }
}

pub struct Options {
    pub snapshot_path: Option<String>,
    pub start_panel: Option<String>,
}

pub fn usage() -> String {
    "usage: fleet-command-gui [--snapshot <path>] [--panel <id>]".to_string()
}

pub fn parse_args(args: &[String]) -> Result<Options, String> {
    let mut opts = Options { snapshot_path: None, start_panel: None };
    let mut i = 0;
    while i < args.len() {
        let a = args[i].as_str();
        if a == "--help" || a == "-h" {
            return Err(usage());
        }
        if a == "--snapshot" || a == "--panel" {
            if i + 1 >= args.len() {
                return Err(format!("{} needs a value\n{}", a, usage()));
            }
            let v = args[i + 1].clone();
            if a == "--snapshot" {
                opts.snapshot_path = Some(v);
            } else {
                opts.start_panel = Some(v);
            }
            i += 2;
        } else {
            return Err(format!("unknown option {}\n{}", a, usage()));
        }
    }
    Ok(opts)
}

pub fn load_panels(snapshot_text: Option<&str>) -> Result<Vec<Panel>, String> {
    match snapshot_text {
        None => Ok(fleet_command_app::panels(&fleet_command_app::demo_snapshot())),
        Some(t) => match fleet_command_app::snapshot_json::snapshot_from_json(t) {
            Ok(s) => Ok(fleet_command_app::panels(&s)),
            Err(e) => Err(e),
        },
    }
}

pub fn tone_class(t: Tone) -> &'static str {
    match t {
        Tone::Calm => "calm",
        Tone::Info => "info",
        Tone::Warn => "warn",
        Tone::Alert => "alert",
        Tone::Done => "done",
    }
}

pub fn key_to_command(key: &str) -> Option<Command> {
    match key {
        "tab" | "right" | "l" => Some(Command::Next),
        "shift-tab" | "left" | "h" => Some(Command::Prev),
        "1" => Some(Command::Select(0)),
        "2" => Some(Command::Select(1)),
        "3" => Some(Command::Select(2)),
        "4" => Some(Command::Select(3)),
        "5" => Some(Command::Select(4)),
        "6" => Some(Command::Select(5)),
        "q" => Some(Command::Quit),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn shell(n: usize) -> Shell {
        let ids = ["overview", "dispatch", "decisions", "health", "thread"];
        let mut v = Vec::new();
        let mut i = 0;
        while i < n {
            v.push(Panel::new(ids[i], ids[i]));
            i += 1;
        }
        Shell::new(v)
    }

    #[test]
    fn starts_at_zero() {
        assert_eq!(shell(3).selected, 0);
    }

    #[test]
    fn next_wraps() {
        let mut s = shell(3);
        s.select_next();
        s.select_next();
        s.select_next();
        assert_eq!(s.selected, 0);
    }

    #[test]
    fn prev_wraps() {
        let mut s = shell(3);
        s.select_prev();
        assert_eq!(s.selected, 2);
    }

    #[test]
    fn empty_never_out_of_range() {
        let mut s = shell(0);
        s.select_next();
        s.select_prev();
        assert_eq!(s.selected, 0);
        assert!(s.current().is_none());
    }

    #[test]
    fn select_id_found_and_missing() {
        let mut s = shell(5);
        assert!(s.select_id("health"));
        assert_eq!(s.selected, 3);
        assert!(!s.select_id("nope"));
        assert_eq!(s.selected, 3);
    }

    #[test]
    fn tab_labels_are_titles() {
        assert_eq!(shell(2).tab_labels(), vec!["overview".to_string(), "dispatch".to_string()]);
    }

    #[test]
    fn tone_classes_are_stable() {
        assert_eq!(tone_class(Tone::Calm), "calm");
        assert_eq!(tone_class(Tone::Info), "info");
        assert_eq!(tone_class(Tone::Warn), "warn");
        assert_eq!(tone_class(Tone::Alert), "alert");
        assert_eq!(tone_class(Tone::Done), "done");
    }

    #[test]
    fn keys_map_to_commands() {
        assert_eq!(key_to_command("tab"), Some(Command::Next));
        assert_eq!(key_to_command("h"), Some(Command::Prev));
        assert_eq!(key_to_command("3"), Some(Command::Select(2)));
        assert_eq!(key_to_command("q"), Some(Command::Quit));
        assert_eq!(key_to_command("z"), None);
    }

    #[test]
    fn select_command_out_of_range_is_ignored() {
        let mut s = shell(2);
        assert!(s.apply(Command::Select(4)));
        assert_eq!(s.selected, 0);
        assert!(!s.apply(Command::Quit));
    }

    fn args(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn parse_no_args_is_empty() {
        let r = parse_args(&args(&[]));
        assert!(r.is_ok());
        if let Ok(o) = r {
            assert!(o.snapshot_path.is_none());
            assert!(o.start_panel.is_none());
        }
    }

    #[test]
    fn parse_snapshot_and_panel() {
        let r = parse_args(&args(&["--snapshot", "a.json", "--panel", "health"]));
        assert!(r.is_ok());
        if let Ok(o) = r {
            assert_eq!(o.snapshot_path, Some("a.json".to_string()));
            assert_eq!(o.start_panel, Some("health".to_string()));
        }
    }

    #[test]
    fn parse_missing_value_is_err() {
        assert!(parse_args(&args(&["--snapshot"])).is_err());
        assert!(parse_args(&args(&["--panel"])).is_err());
    }

    #[test]
    fn parse_unknown_option_is_err_with_usage() {
        match parse_args(&args(&["--bogus"])) {
            Ok(_) => assert!(false),
            Err(e) => assert!(e.contains("usage:")),
        }
    }

    #[test]
    fn parse_help_is_usage_err() {
        match parse_args(&args(&["--help"])) {
            Ok(_) => assert!(false),
            Err(e) => assert_eq!(e, usage()),
        }
    }

    #[test]
    fn load_none_gives_demo_panels() {
        let r = load_panels(None);
        assert!(r.is_ok());
        if let Ok(p) = r {
            assert!(!p.is_empty());
        }
    }

    #[test]
    fn load_bad_snapshot_is_err_not_panic() {
        assert!(load_panels(Some("not json")).is_err());
        assert!(load_panels(Some("")).is_err());
    }

    #[test]
    fn load_round_trips_demo_snapshot() {
        let text = fleet_command_app::snapshot_json::snapshot_to_json(&fleet_command_app::demo_snapshot());
        let r = load_panels(Some(text.as_str()));
        assert!(r.is_ok());
        if let (Ok(a), Ok(b)) = (r, load_panels(None)) {
            assert_eq!(a.len(), b.len());
        }
    }

    #[test]
    fn start_panel_selects_known_id_and_rejects_unknown() {
        let r = load_panels(None);
        assert!(r.is_ok());
        if let Ok(p) = r {
            let mut s = Shell::new(p);
            assert!(s.select_id("health"));
            assert!(!s.select_id("nope"));
        }
    }
}
