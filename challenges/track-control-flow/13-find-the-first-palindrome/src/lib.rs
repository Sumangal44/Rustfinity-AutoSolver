pub fn find_first_palindrome(start: i32, end: i32) -> Option<i32> {
    let (low, high) = if start <= end {
        (start, end)
    } else {
        (end, start)
    };

    if high < 0 {
        return None;
    }

    (low.max(0)..=high).find(|&n| {
        let s = n.to_string();
        s.chars().eq(s.chars().rev())
    })
}
