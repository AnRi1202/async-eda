# async-eda documentation

Start with the [circuit workbench](https://anri1202.github.io/async-eda/#pipe3) to follow two operands from the input registers through a nine-bit adder. The guides below cover the converter, independent benchmarks and physical results.

| Topic | English | 日本語 |
| --- | --- | --- |
| Run the converter and inspect a transaction | [Workbench guide](Workbench%20guide.md) | [はじめての非同期回路変換](はじめての非同期回路変換.md) |
| Convert arbitrary RTL, choose regions, read the correctness conditions | [Desynchronising arbitrary RTL](Desynchronising%20arbitrary%20RTL.md) | [任意の同期 RTL の非同期化](任意の同期RTLの非同期化.md) |
| Understand register regions, handshakes and timing constraints | [Bundled-data design decisions](Bundled-data%20design%20decisions.md) | [束データ方式の決定メモ](束データ方式%20決定メモ.md) |
| Find implemented features, evidence and open work | [Development plan and results](Development%20plan%20and%20results.md) | [開発計画と実験経過](非同期EDAツール%20開発計画書.md) |
| Route a design, size delay lines and read the SDF checks | [Sky130 timing and verification](Sky130%20timing%20and%20verification.md) | [開発計画のフェーズ3](非同期EDAツール%20開発計画書.md#フェーズ-3-の自動制約生成と配線後の遅延合わせ2026-12-07) |
| Compare autonomous GCD with two synchronous implementations | [Autonomous GCD after routing](Autonomous%20GCD%20after%20routing.md) | [自律GCDの配線後検証と比較](自律GCDの配線後検証と同期回路との比較.md) |
| Reproduce the external GCD, Fibonacci and EPFL comparisons | [Public benchmark verification](Public%20benchmark%20verification.md) | [公開ベンチマークの検証](公開ベンチマークの検証.md) |
