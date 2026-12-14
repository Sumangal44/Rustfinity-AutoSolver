#[derive(Debug, PartialEq, Eq)]
enum State {
    Start,
    SawA,
    Accept,
    Reject,
}

impl State {
    fn transition(self, ch: char) -> Self {
        match (self, ch) {
            (State::Start, 'a') => State::SawA,
            (State::SawA, 'b') => State::SawA,
            (State::SawA, 'c') => State::Accept,
            _ => State::Reject,
        }
    }
}

pub fn recognize_pattern(input: &str) -> bool {
    let mut state = State::Start;
    for ch in input.chars() {
        state = state.transition(ch);
        if state == State::Reject {
            return false;
        }
    }
    state == State::Accept
}
