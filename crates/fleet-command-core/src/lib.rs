#![forbid(unsafe_code)]
//! Fleet Command core. The Lean modules under `fsm/FleetCommandFsm` are the source of truth;
//! the Rust step functions must reproduce the golden vectors exactly.

pub mod initiativeprogress;
pub mod json;
pub mod vectors;
// MODULE PORTS: the integration slice adds one `pub mod <module>;` line per landed port
