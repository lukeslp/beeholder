from freebee.counters import Counter


def test_frontier_stride_is_not_thirty_lost_packets_per_notification():
    c = Counter()
    for seq in (0,31,62,93): c.feed(seq,491)
    assert c.mode == "aes-block-stride" and c.gap_events == 0 and c.missing == 0


def test_missing_block_stride_notification_and_wrap():
    c = Counter()
    for seq in (0xFFFFFFE1,0,31,93): c.feed(seq,491)
    assert c.mode == "aes-block-stride" and c.gap_events == 1 and c.missing == 1


def test_legacy_packet_counter_and_unknown_stride_are_distinct():
    c = Counter()
    for seq in (10,11,14): c.feed(seq,491)
    assert c.mode == "notification" and c.missing == 2
    unknown = Counter()
    for seq in (0,15,30): unknown.feed(seq,491)
    assert unknown.mode is None and unknown.missing == 0
