pub fn describe_number(n: i32) -> String {
    if n == 0 {
        String::from("Zero")
    } else if n > 0 && n % 2 == 0 {
        String::from("Positive even")
    } else if n > 0 {
        String::from("Positive odd")
    } else if n % 2 == 0 {
        String::from("Negative even")
    } else {
        String::from("Negative odd")
    }
}
