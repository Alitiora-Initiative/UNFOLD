pub fn checked_add(left: u64, right: u64) -> Option<u64> {
    left.checked_add(right)
}

#[cfg(test)]
mod tests {
    use super::checked_add;

    #[test]
    fn adds_without_overflow() {
        assert_eq!(checked_add(20, 22), Some(42));
    }

    #[test]
    fn rejects_overflow() {
        assert_eq!(checked_add(u64::MAX, 1), None);
    }
}
