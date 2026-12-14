use std::collections::HashMap;

pub fn median(numbers: &mut Vec<i32>) -> f32 {
    if numbers.is_empty() {
        return 0.0;
    }
    numbers.sort();
    let len = numbers.len();
    if len % 2 == 1 {
        numbers[len / 2] as f32
    } else {
        (numbers[len / 2 - 1] + numbers[len / 2]) as f32 / 2.0
    }
}

pub fn mode(numbers: &Vec<i32>) -> Vec<i32> {
    if numbers.is_empty() {
        return Vec::new();
    }

    let mut counts: HashMap<i32, usize> = HashMap::new();
    let mut max_count = 0;

    for &num in numbers {
        let count = counts.entry(num).or_insert(0);
        *count += 1;
        if *count > max_count {
            max_count = *count;
        }
    }

    let mut modes: Vec<i32> = counts
        .into_iter()
        .filter(|&(_, count)| count == max_count)
        .map(|(num, _)| num)
        .collect();
    modes.sort();
    modes
}
