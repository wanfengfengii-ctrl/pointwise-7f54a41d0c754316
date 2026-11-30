def execute_due(inbox, receipts, programme, beat):
    aired = []
    for command in inbox.due_at(programme, beat):
        receipt = receipts.record_first(command)
        inbox.mark_aired(programme, command.request_id)
        aired.append(receipt)
    return tuple(aired)


def execute_flex(flex_inbox, receipts, programme, beat, preference):
    """Settle a flex order that starts at ``beat`` and record its first airing."""
    entry = flex_inbox.select_for_tick(programme, beat, preference)
    if entry is None:
        return None
    if entry.selected_beat != beat:
        # Chosen for the later candidate: keep it until that beat arrives.
        return None
    receipt = receipts.record_first(entry.command, beat)
    flex_inbox.mark_aired(programme, entry.command.request_id, beat)
    return receipt
