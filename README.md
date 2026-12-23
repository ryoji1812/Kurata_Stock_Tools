# 📈 Kurata Stock Tools


<p align="center">
  <a href="https://kurata.streamlit.app/">
    <img src="https://static.streamlit.io/badges/streamlit_badge_black_white.svg">
  </a>
</p>

## [アプリを開く](https://kurata.streamlit.app/)


現代ポートフォリオ理論（MPT）に基づき、**シャープレシオ（リターン÷リスク）が最大になる投資比率**を計算する、株式ポートフォリオの分析ツールです。

使い方と計算の考え方はアプリの「理論と使い方」ページ、版ごとの変更は「更新履歴」ページにあります。

> ⚠️ **免責事項**: 本ツールは過去データに基づく分析を行います。過去の運用実績は将来の運用成果を保証するものではありません。投資判断はご自身の責任で行ってください。

---

## 特徴

- **最適化**: PyPortfolioOpt による最大シャープレシオ（Ledoit-Wolf 共分散推定）。投資比率を自分で指定して分析することもできます
- **ファンドの比較**: 複数のファンドを作り、日経 225 や TOPIX などの指数と並べて比較
- **銘柄の入力**: 証券コードのほか、日本株は銘柄名でも検索可能。複数のコードをまとめて貼り付けできます
- **データ取得**: Yahoo Finance から月次株価を自動取得。株価が見つからない銘柄は、お知らせを出して計算から除きます
- **多国市場対応**: 日本・米国・英国・独・仏・中国・香港・インドの主要ベンチマークと自動 FX 換算
- **グラフ**: 投資比率・累積リターン（期間合計・推移）・効率的フロンティア
- **ダウンロード**: Excel・JSON・PNG と、それらをまとめた ZIP
- **日本語 / 英語**: 表示言語を切り替え可能

---

## 使い方

### 1. Web アプリ（Streamlit）

1. **銘柄を入れる**: 証券コードか銘柄名を入力し、候補から選んで確定します
2. **条件を決める**: 分析期間を選びます。無リスク金利・最小投資比率・対象国などは「詳細設定」にあります
3. **「分析を実行」を押す**: 株価の取得と計算が自動で行われます
4. **結果を見る**: 投資比率、パフォーマンス比較、累積リターン、効率的フロンティアが表示されます
5. **ダウンロードする**: Excel・JSON・グラフを、1つずつ、または ZIP でまとめて保存できます

### 2. Jupyter Notebook

```bash
jupyter notebook portfolio_analysis_notebook.ipynb
```

もとになった版から引き継いだ、アプリとは別に動く Notebook です。v3.0 以降にアプリへ加えた機能は入っていません。

分析したい銘柄コードを `tickers.txt` に1行1コード（または複数をカンマ区切り）で記述してから実行します。

```
# tickers.txt の例
9433
6861,4733
```

---

## 自分のパソコンで動かす

Python 3.11 以上が必要です。使うライブラリは `requirements.txt` にあります。

```bash
git clone https://github.com/ryoji1812/Kurata_Stock_Tools.git
cd Kurata_Stock_Tools
pip install -r requirements.txt
streamlit run app.py
```

ブラウザが自動で開きます（デフォルト: http://localhost:8501）。

#### Docker を使う場合

```bash
docker compose -f build/docker-compose.yml up
```

---

## 設定ファイル

### `benchmarks.json5`

国・地域ごとのベンチマーク指数と FX 換算ティッカーを定義します。

| キー | ベンチマーク | 基準通貨 |
|---|---|---|
| `JP` | 日経 225・TOPIX（TOPIX に連動する ETF） | JPY |
| `US` | S&P 500・NASDAQ 100・ダウ工業株 30 種 | USD |
| `GB` | FTSE 100 | GBP |
| `DE` | DAX | EUR |
| `FR` | CAC 40 | EUR |
| `CN` | CSI 300 | CNY |
| `HK` | ハンセン指数 | HKD |
| `IN` | NIFTY 50 | INR |
| `DEFAULT` | S&P 500 | USD |

---

## 出力

| ファイル | 内容 |
|---|---|
| `analysis_results.xlsx` | 入力した銘柄と期間・ファンドごとの投資比率・パフォーマンス比較 |
| `supplementary_data.xlsx` | 補足データ（銘柄ごとの成績・月ごとの推移） |
| `output.json` | 入力した内容と、グラフ以外の結果のすべて（機械可読形式） |
| `*.png` | 累積リターンと効率的フロンティアのグラフ |
| `portfolios/<name>_<datetime>/` | 上記の自動保存フォルダ |

---

## 管理者向け

- Google ドライブへのバックアップ（`cloud_backup.py`）の認証を取り直すときだけ、`pip install google-auth-oauthlib` が必要です。アプリの動作には使わないため、`requirements.txt` には入れていません。

---

## 出典

- [mayjet/StockSharpeKit](https://github.com/mayjet/StockSharpeKit)（MaysakJet）をもとに開発しています。
- 銘柄名の検索には、EDINET（金融庁）が公開する「EDINETコードリスト」を加工して使用しています。
