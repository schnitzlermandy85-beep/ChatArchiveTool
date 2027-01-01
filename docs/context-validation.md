# 中文离线分析的语境对照检查

这组检查只回答一个问题。同一句话改变少量上下文后，程序是否仍按约定归类？例如，「我来核对」可以作为第一人称接手表述的例子。「领导安排我来核对」只说明文字中出现了分派，无法确认写消息的人是否接受、何时完成。

另有 `tests/test_relationship_context.py` 区分关系边界与物品尺寸、退款和排班。例如“这件衣服不合适”不应归为拒绝邀约。该补充回归不计入下方固定样本，不能推算真实用户聊天的识别准确率。

## 复查方法

在项目根目录执行以下命令。只需 Python 标准库，全程使用测试文件中手写的合成短句，无需聊天记录、账号或网络。

```sh
python3 tests/test_context_validation.py --benchmark
python3 -m unittest discover -s tests -p 'test_context_validation.py' -v
```

第一条命令逐行打印主题、输入、预期和实际结果，任一项不符即返回非零状态。第二条命令还验证重复计数、证据编号、跨角色的引文过滤，以及安慰与拒绝、售后进展与日常确认的区分。输入和预期均在 `tests/test_context_validation.py` 中。

**这是一组与规则共同设计的回归用例。** 每对短句分别计数，两个结果并不独立。未使用真人聊天、独立标注或留出集，符合预期的比例不能估计真实对话上的准确率、召回率或心理状态。

## 结果

在相同的 40 对情感短句上，分别运行 `e3b4eef` 的 `zh-rules-1` 与本次的 `zh-rules-2`。下表各列均为符合预期的条数与用例总数。

| 语境 | 对照示例 | 旧规则 | 当前规则 |
| --- | --- | ---: | ---: |
| 反讽 | 太棒了 / 呵呵，太棒了 | 10/16 | 16/16 |
| 否定 | 我很高兴 / 我高兴不起来 | 9/12 | 12/12 |
| 安慰 | 特别担心 / 别替我担心 | 7/14 | 14/14 |
| 引述 | 我很开心 / 他说：我很开心 | 9/16 | 16/16 |
| 疑问与条件 | 我会很开心 / 如果你能来，我会很开心 | 8/10 | 10/10 |
| 事情进展 | 没问题 / 问题没解决 | 6/12 | 12/12 |
| 合计 | 40 对 | 49/80 | 80/80 |

另有 18 对同事视角短句，主体区分 20/20，语境区分 16/16。旧版没有单列接手和分派句式，故不做这两项的跨版比较。共 58 对、116 条合成输入。

若本地有上述旧提交，可用以下命令在临时目录中复核旧规则的情感计数。命令仅取旧版 `sentiment.py`，测试样本和预期仍使用当前版本。

```sh
python3 - <<'PY'
import subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

with tempfile.TemporaryDirectory() as old:
    source = subprocess.check_output(["git", "show", "e3b4eef:sentiment.py"])
    (Path(old) / "sentiment.py").write_bytes(source)
    sys.path[:0] = [old, "tests"]
    from test_context_validation import EMOTION, emotion
    hits, total = Counter(), Counter()
    for group, a, expected_a, b, expected_b in EMOTION:
        for text, target in ((a, expected_a), (b, expected_b)):
            hits[group] += int(emotion(text) == target)
            total[group] += 1
    for group in total:
        print(group, hits[group], "/", total[group])
    print("合计", sum(hits.values()), "/", sum(total.values()))
PY
```

## 结果如何解读

- 分句与语境（`message_context.py`） 先遮去成对引文和以 `>` 开头的引用行，再识别常见的转述开头、疑问、条件和反讽提示。后续独立句仍可保留自己的线索。
- 情感规则（`sentiment.py`） 每条有效消息只计入正向、负向、混合、未标记中的一类。未标记包含无明显用词和有歧义两种情况。「没问题」单独出现时保持未标记。「问题没解决」记为负向处境线索，不能据此推断发言人不满或另一方失职。「问题没解决，谢谢你帮我」同时含负向处境和正向致谢，计为混合。
- 同事视角（`local_analysis.py`） 先统计话题，再区分第一人称接手表述（`offer`）与分派或请求表述（`assigned`）。疑问、假设、否定等仍可能提到分工，缺乏明确句式时两类均不计（`neither`）。「你来核对，我来汇总」在分工话题中只计一次，两种表述各计一次。报告优先保留每种表述的示例编号，供本机核对。
- 分句依赖标点和有限词表。反讽跨消息、连续多句转述、嵌套或未闭合引号、方言、身份替换和语音转写都可能导致误判。两种表述的计数均无法证明承诺成立或任务完成。遇到歧义时应回看上下文。
