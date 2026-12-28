金额全程使用整数分。折扣频率和舍入位置遵循业务约定。以下示例仅适用于非负金额，按汇总后一次四舍五入。

```python
def net(cents: int, qty: int, percent: int) -> int:
    if cents<0 or qty<1 or not 0<=percent<=100:
        raise ValueError("Invalid quotation")
    return (cents*qty*(100-percent)+50)//100

assert net(1, 1, 50) == 1
assert net(101, 3, 20) == 242
```
