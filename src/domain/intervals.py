from platform_core.models import Problem


def interval(recording, start, end):
    if (
        not recording
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= recording.count
    ):
        raise Problem("采样区间越界。起点必须小于终点，终点不包含在内。")
    for a, b in recording.gaps:
        if start < b and end > a:
            raise Problem(f"区间跨越信号缺口 [{a}, {b})。")


def window(recording, start, end, channels):
    interval(recording, start, end)
    if (
        not channels
        or len(set(channels)) != len(channels)
        or any(type(i) is not int or not 0 <= i < len(recording.channels) for i in channels)
    ):
        raise Problem("通道不存在或重复。")
    return recording.read(start, end, channels)
