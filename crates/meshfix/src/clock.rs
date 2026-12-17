//! The clock of the step times. `std::time::Instant` panics in a browser
//! (wasm32-unknown-unknown has no clock); `web_time::Instant` uses
//! `performance.now()` there and is `std::time::Instant` on the other
//! targets.

pub use web_time::Instant;
