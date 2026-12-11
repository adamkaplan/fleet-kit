//! Thin GPUI window. The only file that imports gpui. Written blind: never compiled.
//! Every gpui-specific block is marked UNVERIFIED-GPUI.
#![forbid(unsafe_code)]

mod model;

use model::{key_to_command, tone_class, Command, Shell};

// UNVERIFIED-GPUI: imports
use gpui::{
    div, px, rgb, App, Application, Context, IntoElement, KeyDownEvent, ParentElement, Render,
    Styled, Window, WindowOptions,
};

fn colour(class: &str) -> u32 {
    match class {
        "info" => ACCENT,
        "warn" => 0xe0af68,
        "alert" => 0xf7768e,
        "done" => 0x9ece6a,
        _ => MUTED,
    }
}

const BACKGROUND: u32 = 0x1a1b26;
const ACCENT: u32 = 0x7aa2f7;
const MUTED: u32 = 0x9aa0a6;

struct View {
    shell: Shell,
}

// UNVERIFIED-GPUI: Render impl and element builder calls
impl Render for View {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let mut tabs = div().flex().flex_row().gap_4();
        let labels = self.shell.tab_labels();
        let mut i = 0;
        while i < labels.len() {
            let c = if i == self.shell.selected { ACCENT } else { MUTED };
            tabs = tabs.child(div().text_color(rgb(c)).child(format!("{} {}", i + 1, labels[i])));
            i += 1;
        }
        let mut body = div().flex().flex_col().gap_1();
        if let Some(p) = self.shell.current() {
            for line in p.lines.iter() {
                let c = colour(tone_class(line.tone));
                body = body.child(div().text_color(rgb(c)).child(line.text.clone()));
            }
        }
        div()
            .flex()
            .flex_col()
            .gap_4()
            .size_full()
            .p(px(24.0))
            .bg(rgb(BACKGROUND))
            .font_family("monospace")
            .on_key_down(cx.listener(|this, ev: &KeyDownEvent, _window, cx| {
                if !handle_key(&mut this.shell, ev) {
                    cx.quit();
                }
                cx.notify();
            }))
            .child(tabs)
            .child(body)
    }
}

fn main() {
    let snapshot = fleet_command_app::demo_snapshot();
    let panels = fleet_command_app::panels(&snapshot);
    // UNVERIFIED-GPUI: application start-up, window creation and key handling
    Application::new().run(move |cx: &mut App| {
        let shell = Shell::new(panels);
        let _ = cx.open_window(WindowOptions::default(), move |_window, cx| {
            cx.new(|_cx| View { shell: shell })
        });
    });
}

// UNVERIFIED-GPUI: key event hookup (event type and key name accessor)
fn handle_key(shell: &mut Shell, ev: &KeyDownEvent) -> bool {
    let key = ev.keystroke.key.clone();
    match key_to_command(&key) {
        Some(Command::Quit) => false,
        Some(c) => shell.apply(c),
        None => true,
    }
}
