pub fn update_slice(slice: &mut [i32], indices: &[usize], value: i32) {
    for &index in indices {
        if let Some(elem) = slice.get_mut(index) {
            *elem = value;
        }
    }
}
