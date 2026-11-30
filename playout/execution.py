def execute_due(inbox, receipts, programme, beat):
    aired = []
    for command in inbox.due_at(programme, beat):
        receipt = receipts.record_first(command)
        inbox.mark_aired(programme, command.request_id)
        aired.append(receipt)
    return tuple(aired)
