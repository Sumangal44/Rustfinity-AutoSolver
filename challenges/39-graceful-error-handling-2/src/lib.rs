use std::error::Error;
use std::fmt;

// 1. Finish the definition
#[derive(Debug, PartialEq)]
pub enum ParsePercentageError {
    InvalidInput,
    OutOfRange,
}

// 2. Implement the `Error` trait
impl fmt::Display for ParsePercentageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ParsePercentageError::InvalidInput => write!(f, "Invalid input: not a valid number"),
            ParsePercentageError::OutOfRange => {
                write!(f, "Percentage out of range: must be between 0 and 100")
            }
        }
    }
}

impl Error for ParsePercentageError {}

pub fn parse_percentage(input: &str) -> Result<u8, ParsePercentageError> {
    // 3. Implement this function
    let num: i64 = input
        .parse()
        .map_err(|_| ParsePercentageError::InvalidInput)?;
    if (0..=100).contains(&num) {
        Ok(num as u8)
    } else {
        Err(ParsePercentageError::OutOfRange)
    }
}

// Example usage
pub fn main() {
    let result = parse_percentage("50");
    println!("{:?}", result); // Should print: Ok(50)

    let result = parse_percentage("101");
    println!("{:?}", result); // Should print: Err(ParsePercentageError::OutOfRange)

    let result = parse_percentage("abc");
    println!("{:?}", result); // Should print: Err(ParsePercentageError::InvalidInput)
}
