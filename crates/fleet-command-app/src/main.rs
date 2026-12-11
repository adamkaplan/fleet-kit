fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (code, out) = fleet_command_app::run(&args);
    print!("{}", out);
    std::process::exit(code);
}
