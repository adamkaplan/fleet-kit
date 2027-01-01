fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("--kernel-replay") {
        let result = match args.as_slice() {
            [_, path] => fleet_command_app::fleet_kernel_client::replay_file(path),
            _ => Err("usage: fleet-command --kernel-replay <vectors.json>".into()),
        };
        match result {
            Ok(report) => println!("{}", report.to_string_sorted()),
            Err(reason) => {
                eprintln!("{reason}");
                std::process::exit(1);
            }
        }
        return;
    }
    let text = fleet_command_app::snapshot_arg_or_exit(&args);
    let (code, out) = fleet_command_app::run_with_snapshot(&args, text.as_deref());
    print!("{}", out);
    std::process::exit(code);
}
