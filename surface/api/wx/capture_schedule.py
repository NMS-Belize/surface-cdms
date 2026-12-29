"""Times refer to one station-local calendar date."""
from datetime import time
from django.core.exceptions import ValidationError


def observation_times(form):
    step = form.interval_seconds
    empty = form.start_time is None and form.end_time is None
    if form.form_type == 'daily':
        if step != 86400 or form.schedule_type or not empty:
            raise ValidationError('Daily forms use station-local midnight.')
        return (time.min,)

    if (form.form_type != 'intraday' or type(step) is not int or
            not 60 <= step < 86400 or step % 60):
        raise ValidationError('Choose a whole number of minutes under one day.')

    if form.schedule_type == 'full_day' and empty:
        if 86400 % step:
            raise ValidationError('The interval must divide evenly into 24 hours.')
        start, stop = 0, 86400
    elif form.schedule_type == 'range':
        def seconds(value):
            if not isinstance(value, time) or value.second or value.microsecond or value.tzinfo:
                raise ValidationError('Enter local start and end times in HH:MM.')
            return value.hour * 3600 + value.minute * 60
        start, end = seconds(form.start_time), seconds(form.end_time)
        if end <= start or (end - start) % step:
            raise ValidationError('End must follow start by a whole number of intervals.')
        stop = end + 1
    else:
        raise ValidationError('Choose full day or a valid time range.')
    return tuple(time(s // 3600, s % 3600 // 60) for s in range(start, stop, step))
