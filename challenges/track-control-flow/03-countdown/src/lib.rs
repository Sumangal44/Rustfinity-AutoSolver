pub fn countdown(n: u32) -> Vec<u32> {
    let mut result = Vec::with_capacity((n as usize) + 1);
    let mut current = n;
    while current > 0 {
        result.push(current);
        current -= 1;
    }
    result.push(0);
    result
}
