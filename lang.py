"""
lang.py — Language dictionary and translation helper.
All UI text is defined here. Use get_text(key, lang) to translate.
"""

_L: dict[str, dict[str, str]] = {
    "JP": {
        # ── App ────────────────────────────────────────────────────────────
        "app_notice": (
            "本アプリは **日経ストックリーグ** 向けのポートフォリオ分析ツールです。"
            "過去の株価データをもとに最適配分を計算し、分析結果とデータを提供することを目的としています。"
        ),
        "app_description": (
            "候補銘柄を入力すると、**シャープレシオ（リターン÷リスク）が最大**になる"
            "配分比率を自動計算します。投資比率を指定して分析することもできます。"
        ),
        # ── Basic settings ─────────────────────────────────────────────────
        "label_portfolio_name": "ポートフォリオ名",
        "label_period":         "分析期間",
        "label_start_date":     "分析開始日",
        "label_end_date":       "分析終了日",
        # ── Advanced settings ──────────────────────────────────────────────
        "section_period":      "📅 期間設定",
        "section_period_settings": "📅 分析期間・設定",
        "section_advanced":    "⚙️ 詳細設定",
        "label_risk_free_rate": "無リスク金利",
        "desc_risk_free_rate":  "シャープレシオ計算に使う金利（% で入力）",
        "label_min_weight":     "最小投資比率",
        "desc_min_weight":      "各銘柄への最小割り当て比率（% で入力、0 = 制約なし）。比率を指定したファンドには適用されません",
        "warn_min_weight":      "最小投資比率を 0% 以外に設定すると、効率的フロンティアの図は表示されません",
        "label_user_country":   "対象国",
        "desc_user_country":    "銘柄検索の優先国とベンチマーク指数の選択に使用",
        "label_mdd_threshold":  "最大ドローダウン閾値",
        "desc_mdd_threshold":   "これを超える下落率の銘柄を効率的フロンティア上で赤くハイライト（除外はしない）",
        "label_min_months":     "短期銘柄判定（月数）",
        "desc_min_months":      "この月数未満の銘柄を、効率的フロンティアで▲（短期銘柄）表示",
        # ── Symbol input ───────────────────────────────────────────────────
        "section_symbols":    "📋 銘柄入力",
        "sym_table_hint":     "証券コードまたは日本株の銘柄名（例: トヨタ）を入力し、候補から選んで確定してください。複数を「,」や改行で区切って一度に貼り付けることもできます。",
        "edinet_attribution": "銘柄名検索には、EDINET（金融庁）が公開する「EDINETコードリスト」を加工して使用しています。"
                              "出典: [EDINET（金融庁）](https://disclosure2.edinet-fsa.go.jp/) ／ "
                              "[公共データ利用規約（第1.0版）](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0) ／ "
                              "加工: Ryoji Okoshi",
        "col_symbol":         "コード",
        "col_name":           "銘柄名",
        "col_exchange":       "取引所",
        "col_country":        "国",
        "col_status":         "状態",
        "col_weight_short":   "比率(%)",
        "btn_equalize":       "均等に配分",
        "weight_total":       "合計 {sum}%",
        "symbol_count":       "銘柄数 {n}",
        "invest_count":       "投資する銘柄数：{n}",
        "weight_mode_fixed":  "比率を指定",
        "help_weight_fixed":  "通常はチェック不要です（シャープレシオが最大になる投資比率を自動で計算します）。銘柄ごとの投資比率を自分で決めたいときだけ、チェックを入れて入力してください。",
        "status_confirmed":   "✅ 確定",
        "status_not_found":   "⚠️ 見つかりません",
        "btn_add_symbol":     "＋ 銘柄を追加",
        "btn_run":            "▶ 分析を実行",
        "placeholder_symbol": "例: 6861",
        "suggestion_header":  "候補（クリックで確定）",
        "warn_has_unconfirmed":  "⚠️ 未確認の銘柄があります。全銘柄を確定してから実行してください。",
        "warn_no_confirmed":     "⚠️ 銘柄が入力されていません。",
        "warn_no_start_date":    "⚠️ 分析開始日を選択してください。",
        "warn_date_order":       "⚠️ 分析開始日は終了日より前にしてください。",
        "warn_weight_blank":     "⚠️ {name}：比率が未入力の銘柄があります。",
        "warn_weight_invalid":   "⚠️ {name}：比率に数値でない値があります。",
        "warn_weight_sum":       "⚠️ {name}：投資比率の合計が {sum}% です。100% にしてください。",
        "warn_name_duplicate":   "⚠️ ファンド名「{name}」が重複しています。別の名前にしてください。",
        "warn_name_benchmark":   "⚠️ ファンド名「{name}」は比較する指数と同じです。別の名前にしてください。",
        # ── Progress ───────────────────────────────────────────────────────
        "step_download":  "株価データを取得中...",
        "step_shortterm": "短期銘柄を確認中...",
        "step_mdd":       "最大ドローダウンを計算中...",
        "step_optimize":  "ポートフォリオを最適化中...",
        "step_risk":      "リスク指標を計算中...",
        "step_bench":     "ベンチマークと比較中...",
        "step_done":      "✅ 分析完了",
        "analysis_error": "分析中にエラーが発生しました",
        # ── Results sections ───────────────────────────────────────────────
        "section_weights":    "最適投資比率",
        "desc_weights": (
            "ファンド全体のシャープレシオが最大になるように、各銘柄への配分比率を最適化した結果です。"
            "比率は、銘柄1つ1つの成績の順位ではなく、ほかの銘柄との値動きの違いも含めた組み合わせで決まります。"
        ),
        "section_weights_mixed": "投資比率",
        "desc_weights_mixed": (
            "「最適化」のファンドはシャープレシオが最大になるよう配分した比率、"
            "「比率を指定」のファンドは入力した比率です。"
        ),
        "tag_optimize":       "（最適化）",
        "tag_fixed":          "（指定）",
        "desc_frontier_fixed": "◆が指定した比率のポートフォリオ、黄色の■が同じ銘柄で最適化した場合のポートフォリオです。",
        "chart_fixed_pf":     "指定比率のポートフォリオ",
        "section_performance": "パフォーマンス比較",
        "desc_performance": (
            "ポートフォリオと市場指数の成績を比較します。"
            "ベータが1未満なら市場全体より値動きが小さく、"
            "情報比率が高いほどベンチマーク超過リターンの安定性が高いことを示します。"
        ),
        "note_performance": (
            "※この表は、分析期間中にこの投資比率で実際に保有していた場合の成績（実績値）です。"
            "レポートなどで成績を示すときは、この表の値を使ってください。"
            "効率的フロンティアの図とExcelのリスク・シャープレシオは、偶然による極端な値を和らげる補正をして計算しているため、"
            "この表の値と少し異なります。"
        ),
        "err_no_price_data": "株価データのある銘柄がないため、分析できませんでした。上場廃止などの可能性があります。投資比率や分析期間も確認してください。問題がなければ、時間をおいて試してください。",
        "err_prices_refused": "株価の取得元（Yahoo Finance）が混み合っていて、株価がそろいませんでした。しばらく待ってから、もう一度「分析を実行」を押してください。",
        "asset_label":       "{code}（{name}）",
        "note_period":       "分析期間：{start} 〜 {end}",
        "note_missing":      "⚠️ {fund}：次の銘柄は株価データがないため、計算から除きました。上場廃止などの可能性があります。",
        "note_reweighted":   "なお、指定した比率は、残りの銘柄で合計100%になるように配分し直しています。",
        "note_dropped_fund": "⚠️ {fund}：株価データのある銘柄がないため、結果に含めていません。上場廃止などの可能性があります。",
        "note_opt_rfr_zero": "⚠️ {fund}：無リスク金利（{rfr}%）が、すべての銘柄の期待年率リターン以上のため、シャープレシオが最大になる比率を求められません。無リスク金利を0%として計算した比率を表示しています。",
        "note_opt_min_vol":  "⚠️ {fund}：シャープレシオが最大になる比率を計算できなかったため、代わりにリスクが最も小さくなる比率を表示しています。すべての銘柄の期待年率リターンがマイナスのときなどに起こります。",
        "note_jumps":        "次の株価は、その月の前後でつながっていない可能性があります（上場廃止や会社の再編など）。",
        "note_more":         "ほか{n}件",
        "note_bench_none":   "{name}は、この期間のデータを取得できないため、比較に含めていません。",
        "note_bench_start":  "{name}のデータは{month}からです。{name}の成績は、その期間だけで計算しています。",
        "data_note_title":   "データ期間についての注意（{funds}）",
        "note_short_period": "**分析期間が短すぎます（{n}か月）**\n\n月ごとのデータが少ないため、投資比率やシャープレシオなどの結果は当てになりません。分析開始日を早めて、12か月以上にすることをおすすめします。",
        "note_equal_weight": "{fund}：最小投資比率（{mw}%）が「100 ÷ 銘柄数」（{n}銘柄で {eq}%）より大きいため、全銘柄を均等（{eq}%ずつ）に配分しました。",
        "note_lang_changed": "言語を切り替えたので、結果を表示できません。もう一度「▶ 分析を実行」を押してください。",
        # a fund whose results start later than the indices: one visible note, by period
        "data_note_late_title":   "**{fund}：分析期間の一部しか使えていません**",
        "data_note_late_cause":   "{tickers}しかデータがありません（分析期間は{period}か月）。",
        "data_note_late_zero":    "全銘柄がそろう月が少ないため、投資比率の計算では、データのない期間（上場前など）を「リターン0%」とみなしました。この銘柄はリスクやリターンが実際とずれて見えます。",
        "data_note_late_lead":    "そのため、計算に使っている期間が、次のように分かれています。",
        "data_note_late_item":    "- **{start}〜（{n}か月）**：{what}",
        "data_note_late_weights": "このファンドの投資比率（効率的フロンティアの図を含む）",
        "data_note_late_results": "このファンドの成績（パフォーマンス比較の表とグラフ）",
        "data_note_late_both":    "このファンドの投資比率（効率的フロンティアの図を含む）と、成績（パフォーマンス比較の表とグラフ）",
        "data_note_late_end":     "このままでは、{benches} と「{fund}」が同じ期間で比べられません。比べるときは、分析開始日を {start} にするか、データの短い銘柄を見直してください。",
        "data_note_sep":     "・",
        "data_note_ticker":  "「{sym} {name}」は{n}か月分",
        "data_note_short": (
            "**{fund}：分析期間の一部しか使えていません**\n\n"
            "{tickers}しかデータがありません（分析期間は{period}か月）。\n\n"
            "そのため、このファンドの投資比率を決める計算（効率的フロンティアの図を含む）では、"
            "**リターンとリスクを全銘柄とも、データがそろう{risk}か月（{start}〜）だけで計算**しています。"
            "パフォーマンス比較の表は分析期間全体（{period}か月）の実績なので、図と表の値は一致しません。\n\n"
            "このままの結果を使っても構いませんが、期間をそろえたい場合は、"
            "分析開始日を {start} にするか、この銘柄を外して比べることをおすすめします。"
        ),
        "data_note_zero": (
            "**{fund}：データの短い銘柄があります**\n\n"
            "{tickers}しかデータがありません（分析期間は{period}か月）。\n\n"
            "全銘柄がそろう月が少ないため、データのない期間（上場前など）を「リターン0%」とみなして計算しました。"
            "この銘柄はリスクやリターンが実際とずれて見えます。\n\n"
            "このままの結果を使っても構いませんが、より正確に比べたい場合は、"
            "分析期間を短くするか、この銘柄を外して比べることをおすすめします。"
        ),
        "section_comparison_funds": "比較ファンド（任意）",
        "comp_fund_hint": "比較対象のファンドの銘柄を入力してください。メインと同じ最適化処理を行い、1つのファンドとして全比較チャートに表示されます。",
        "comp_fund_name_label": "比較ファンド名",
        "comp_fund_name_placeholder": "例: テック系ファンド",
        # ── Multi-fund UI ──────────────────────────────────────────────────
        "section_funds":          "📋 ファンド管理",
        "fund_list_header":       "ファンド一覧",
        "fund_name_label":        "ファンド名",
        "fund_name_placeholder":  "例: テック系ファンド",
        "fund_symbols_label":     "投資銘柄",
        "btn_add_fund":           "＋ ファンドを追加",
        "btn_del_fund":           "削除",
        "btn_cancel":             "キャンセル",
        "hint_close_fund":        "このファンドを削除",
        "dlg_del_fund_title":     "ファンドの削除",
        "msg_del_fund_confirm":   "「{name}」（確定済み {n} 銘柄）を削除しますか？この操作は元に戻せません。",
        "fund_default_name":      "ファンド",
        "fund_confirmed_count":   "銘柄 確定済み",
        "fund_chart_style_label": "グラフの色",
        "fund_line_style_label":  "線のスタイル",
        "fund_tab_empty":         "ファンドを追加してください",
        "warn_no_funds":          "⚠️ ファンドが作成されていません。",
        "warn_fund_no_confirmed": "⚠️ 確定済み銘柄のないファンドがあります: {names}",
        "section_chart_colors": "グラフのスタイル設定",
        "color_portfolio_label": "ポートフォリオ",
        "color_bench_label": "ベンチマーク",
        "col_header_series": "系列名",
        "col_header_color": "色",
        "col_header_style": "線のスタイル",
        "style_solid": "実線",
        "style_dashed": "破線",
        "style_dotted": "点線",
        "style_dashdot": "一点鎖線",
        "section_cum_bar":  "累積リターン比較",
        "desc_cum_bar":     "分析期間全体の合計リターンを棒グラフで比較します。",
        "section_frontier": "効率的フロンティア",
        "label_show_assets": "銘柄の点を表示",
        "help_show_assets":  "オフにすると、全ファンドの図とダウンロードするPNGから銘柄の点を消します。計算結果は変わりません。",
        "label_show_bench":  "{names} を表示",
        "help_show_bench":   "オフにすると、「累積リターン比較」と「累積リターン推移」のグラフと、ダウンロードするPNGから {names} を消します。表と計算結果は変わりません。",
        "desc_frontier": (
            "横軸がリスク（値動きの大きさ）、縦軸がリターン（利益率）です。"
            "黄色の■が今回の最適ポートフォリオ、赤い点は大きな下落を経験した銘柄です。"
        ),
        "desc_frontier_no_assets": (
            "横軸がリスク（値動きの大きさ）、縦軸がリターン（利益率）です。"
            "黄色の■が今回の最適ポートフォリオです。"
        ),
        "msg_frontier_hidden": (
            "最小投資比率（{pct}%）を設定しているため、効率的フロンティアの図は表示していません。"
            "最小投資比率の制約があると、最適ポートフォリオ（黄色の■）が効率的フロンティアの曲線上に乗らず、"
            "図が正しい形になりません。図が必要な場合は、最小投資比率を 0% にして分析してください。"
        ),
        "section_cum_line": "累積リターン推移",
        "desc_cum_line":    "投資開始時を0%として時系列のリターン推移を表します。",
        # ── DataFrame columns ──────────────────────────────────────────────
        "col_portfolio":   "ポートフォリオ/指数",
        "col_sharpe":      "シャープレシオ",
        "col_ann_return":  "年率平均リターン",
        "col_ann_risk":    "年率リスク",
        "col_cum_return":  "累積リターン",
        "col_beta":        "ベータ",
        "col_var":         "VaR(95%)",
        "col_cvar":        "CVaR(95%)",
        "col_ir":          "情報比率",
        "col_ticker_name": "証券コード/銘柄名",
        "col_weight":      "投資比率 (%)",
        "col_total":       "合計",
        # ── Chart axis / legend labels ─────────────────────────────────────
        "chart_date":           "日付",
        "chart_cum_ret":        "累積リターン (%)",
        "chart_risk":           "年率ボラティリティ (%)",
        "chart_return":         "年率期待リターン (%)",
        "chart_weight_pct":     "投資比率 (%)",
        "chart_frontier_curve": "効率的フロンティア",
        "chart_cml":            "資本市場線",
        "chart_optimal":        "最適ポートフォリオ",
        "chart_short_term":     "短期銘柄",
        "chart_high_mdd":       "高MDD銘柄",
        "chart_short_high_mdd": "短期・高MDD銘柄",
        "chart_asset":          "銘柄",
        "chart_series":         "系列",
        # ── Chart titles (for mpl) ─────────────────────────────────────────
        "cum_bar_title":  "累積リターン比較（ポートフォリオ vs ベンチマーク）",
        "cum_bar_ylabel": "累積リターン (%)",
        "ef_title":       "効率的フロンティア",
        "ef_xlabel":      "年率ボラティリティ (%)",
        "ef_ylabel":      "年率期待リターン (%)",
        "cum_line_title": "累積リターン推移",
        # ── Download buttons ──────────────────────────────────────────────
        "btn_download_png":   "📥 グラフをダウンロード (.png)",
        "btn_download_all":   "📦 全ファイルをダウンロード (.zip)",
        "download_xlsx":      "📊 Excelをダウンロード",
        "download_json":      "📄 JSONをダウンロード",
        "download_extra":     "📎 補足データ (.xlsx)",
        # ── Excel internals ────────────────────────────────────────────────
        "sheet_input":       "入力シート",
        "sheet_result":      "結果シート",
        "col_code":          "証券コード",
        "excel_calc_date":   "最終計算日時",
        "excel_opt_type":    "最適化タイプ",
        "excel_opt_tangent": "接点",
        "excel_opt_fixed":   "比率指定（最適化なし）",
        "excel_opt_min_vol": "最小リスク（シャープレシオ最大を計算できなかったため）",
        "excel_opt_tangent_rfr0": "接点（無リスク金利0%で計算）",
        "excel_exp_return":  "期待年率リターン（見積もり）",
        "excel_ann_risk":    "年率リスク（見積もり）",
        "excel_sharpe":      "シャープレシオ（見積もり）",
        "excel_perf_title":  "パフォーマンス比較サマリー",
        "xl_fund":           "ファンド",
        "xl_name":           "銘柄名",
        "xl_input_weight":   "指定した比率",
        "xl_period":         "分析期間",
        "xl_count":          "銘柄数",
        "xl_window":         "計算に使った期間",
        "xl_weight":         "投資比率",
        "xl_n_assets":       "{n}銘柄",
        "xl_months":         "{start}〜{end}（{n}か月）",
        "xl_note_estimate":  "※（見積もり）の3列は比率を決めるための値で、成績ではありません。レポートに成績を書くときは「パフォーマンス比較サマリー」の値を使ってください。",
        "xl_notes":          "注意",
        "xl_note_missing":   "株価データがないため除外（上場廃止などの可能性）",
        "xl_note_zero":      "比率0%（投資しない）",
        "xl_note_short":     "データが{n}か月分のみ（分析期間は{p}か月）",
        "xl_note_reweighted": "指定した比率を、残りの銘柄で合計100%に配分し直した",
        "xl_note_zero_filled": "全銘柄がそろう月が少ないため、データのない期間を「リターン0%」とみなして計算した",
        "xl_note_equal":     "最小投資比率が「100÷銘柄数」より大きいため、全銘柄を均等に配分した",
        "xl_note_perf1":     "※この表は、分析期間中にこの投資比率で実際に保有していた場合の成績（実績値）です。",
        "xl_note_perf2":     "※レポートなどで成績を示すときは、この表の値を使ってください。",
        # ── Second Excel file (supplementary_data.xlsx) ─────────────────────
        "sup_sheet_stocks":  "成績の内訳",
        "sup_sheet_months":  "月ごとの推移",
        "sup_funds":         "ファンドと指数の成績",
        "sup_fund_stocks":   "{fund}：銘柄ごとの成績",
        "sup_month":         "年月",
        "sup_note_actual":   "※分析期間中にこの投資比率で保有していた場合の実績値です。月ごとの株価（配当と株式分割を調整した値）から計算しています。",
        "sup_note_same":     "※計算のしかたは、パフォーマンス比較の表と同じです。",
        "sup_note_zero":     "※灰色の行は、投資比率が0%の銘柄です。",
        "sup_note_base":     "※最初の月の終わりを100とした値です。たとえば150なら、そこから50%増えたことを表します。",
        "sup_note_late":     "※途中で上場した銘柄は、データがある最初の月を100としています。",
        "sup_note_adjusted": "※配当と株式分割を調整した値なので、実際の株価とは異なります。最後の月は、分析終了日の前日までの値です。",
        # ── JSON (output.json) ─────────────────────────────────────────────
        "js_input":          "入力データ",
        "js_output":         "出力データ",
        "js_percent":        "{name}（%）",
        "js_colon":          "：",
        "js_funds":          "ファンド",
        "js_stocks":         "銘柄",
        "js_mode":           "比率の決め方",
        "js_mode_auto":      "自動で計算",
        "js_mode_given":     "指定した比率",
        "js_estimate":       "見積もり（比率を決めるための値で、成績ではない）",
        "js_exp_return":     "期待年率リターン",
        "js_performance":    "パフォーマンス比較（この投資比率で保有していた場合の実績値）",
        "js_by_stock":       "銘柄ごとの成績（実績値）",
        "js_months":         "月ごとの推移（最初の月の終わりを100とした値）",
        "js_dropped":        "結果に含めていないファンド（株価データがないため）",
    },
    # ─────────────────────────────────────────────────────────────────────
    "EN": {
        "app_notice": (
            "This tool is designed for **Nikkei Stock League** portfolio analysis. "
            "It calculates optimal allocations based on historical data and is intended "
            "to provide analysis and data."
        ),
        "app_description": (
            "Enter your candidate stocks and this tool automatically calculates the allocation "
            "that **maximizes the Sharpe ratio** (return per unit of risk). "
            "You can also analyze with weights you specify."
        ),
        "label_portfolio_name": "Portfolio Name",
        "label_period":         "Analysis Period",
        "label_start_date":     "Start Date",
        "label_end_date":       "End Date",
        "section_period":      "📅 Analysis Period",
        "section_period_settings": "📅 Analysis Period & Settings",
        "section_advanced":    "⚙️ Advanced Settings",
        "label_risk_free_rate": "Risk-Free Rate",
        "desc_risk_free_rate":  "Rate used for Sharpe ratio calculation (enter as %)",
        "label_min_weight":     "Minimum Weight",
        "desc_min_weight":      "Minimum allocation per asset (enter as %, 0 = no constraint). Not applied to funds with specified weights",
        "warn_min_weight":      "With a min weight above 0%, the Efficient Frontier chart is not shown",
        "label_user_country":   "Country",
        "desc_user_country":    "Used to prioritize stock search and select benchmark indices",
        "label_mdd_threshold":  "MDD Threshold",
        "desc_mdd_threshold":   "Assets exceeding this drawdown are highlighted red on the frontier (not excluded)",
        "label_min_months":     "Short-term Threshold (months)",
        "desc_min_months":      "Assets with fewer months are marked ▲ (Short-term Asset) on the efficient frontier",
        "section_symbols":    "📋 Stock Symbols",
        "sym_table_hint":     "Enter ticker symbols (or a Japanese company name, e.g. トヨタ) and select from suggestions to confirm. You can paste multiple entries separated by commas or new lines.",
        "edinet_attribution": "Company-name search uses the EDINET Code List published by EDINET (Financial Services Agency of Japan), processed for this app. "
                              "Source: [EDINET (FSA)](https://disclosure2.edinet-fsa.go.jp/) / "
                              "[Public Data License v1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0) / "
                              "Processed by: Ryoji Okoshi",
        "col_symbol":         "Symbol",
        "col_name":           "Name",
        "col_exchange":       "Exchange",
        "col_country":        "Country",
        "col_status":         "Status",
        "col_weight_short":   "Weight(%)",
        "btn_equalize":       "Split equally",
        "weight_total":       "Total {sum}%",
        "symbol_count":       "Assets {n}",
        "invest_count":       "Assets with a weight: {n}",
        "weight_mode_fixed":  "Specify weights",
        "help_weight_fixed":  "Usually leave this unchecked (the weights that maximize the Sharpe ratio are calculated automatically). Check it only when you want to enter each asset's weight yourself.",
        "status_confirmed":   "✅ Confirmed",
        "status_not_found":   "⚠️ Not found",
        "btn_add_symbol":     "＋ Add Symbol",
        "btn_run":            "▶ Run Analysis",
        "placeholder_symbol": "e.g. AAPL",
        "suggestion_header":  "Suggestions (click to confirm)",
        "warn_has_unconfirmed":  "⚠️ Some symbols are not confirmed. Please confirm all symbols before running.",
        "warn_no_confirmed":     "⚠️ No symbols entered.",
        "warn_no_start_date":    "⚠️ Please select a start date.",
        "warn_date_order":       "⚠️ Start date must be before the end date.",
        "warn_weight_blank":     "⚠️ {name}: some weights are not entered.",
        "warn_weight_invalid":   "⚠️ {name}: some weights are not numbers.",
        "warn_weight_sum":       "⚠️ {name}: weights add up to {sum}%. Make them 100%.",
        "warn_name_duplicate":   "⚠️ Fund name “{name}” is used more than once. Please use different names.",
        "warn_name_benchmark":   "⚠️ Fund name “{name}” is the name of a benchmark index. Please use a different name.",
        "step_download":  "Downloading price data...",
        "step_shortterm": "Checking short-term assets...",
        "step_mdd":       "Computing max drawdown...",
        "step_optimize":  "Optimizing portfolio...",
        "step_risk":      "Computing risk metrics...",
        "step_bench":     "Comparing benchmarks...",
        "step_done":      "✅ Analysis complete",
        "analysis_error": "An error occurred during analysis",
        "section_weights":    "Optimal Portfolio Weights",
        "desc_weights": (
            "Weights optimized to maximize the Sharpe ratio of the whole portfolio. "
            "They depend on how the assets move relative to each other, not on each asset's own ranking."
        ),
        "section_weights_mixed": "Portfolio Weights",
        "desc_weights_mixed": (
            "Optimized funds use the weights that maximize the Sharpe ratio; "
            "funds with specified weights use the weights you entered."
        ),
        "tag_optimize":       " (optimized)",
        "tag_fixed":          " (specified)",
        "desc_frontier_fixed": "◆ = your specified weights; yellow ■ = the optimal portfolio of the same assets.",
        "chart_fixed_pf":     "Specified Weights",
        "section_performance": "Performance Summary",
        "desc_performance": (
            "Compares your portfolio against market benchmarks. "
            "Beta below 1 means lower market sensitivity. "
            "A higher Info Ratio means more consistent outperformance."
        ),
        "note_performance": (
            "* This table shows how the portfolio actually performed over the analysis period with these weights. "
            "Use these values when reporting performance. "
            "The risk and Sharpe ratio on the efficient frontier chart and in Excel are calculated with an "
            "adjustment that dampens extreme values arising by chance, so they differ slightly from this table."
        ),
        "err_no_price_data": "The analysis could not run because none of the stocks has price data. They may have been delisted. Please also check the weights and the analysis period. If nothing is wrong, try again later.",
        "err_prices_refused": "Yahoo Finance, the source of the prices, is busy, so not all prices could be fetched. Please wait a while, then click \"Run Analysis\" again.",
        "asset_label":       "{code} ({name})",
        "note_period":       "Analysis period: {start} – {end}",
        "note_missing":      "⚠️ {fund}: the following stocks were left out of the calculation because they have no price data. They may have been delisted.",
        "note_reweighted":   " The specified weights were rescaled so that the remaining stocks add up to 100%.",
        "note_dropped_fund": "⚠️ {fund}: not in the results, because none of its stocks has price data. They may have been delisted.",
        "note_opt_rfr_zero": "⚠️ {fund}: the risk-free rate ({rfr}%) is not below the expected annual return of any asset, so the maximum-Sharpe weights cannot be found. The weights shown were computed with a 0% risk-free rate.",
        "note_opt_min_vol":  "⚠️ {fund}: the maximum-Sharpe weights could not be computed, so the minimum-risk weights are shown instead. This happens, for example, when every asset has a negative expected annual return.",
        "note_jumps":        "These prices may not be continuous around that month (for example, because of a delisting or a reorganization).",
        "note_more":         "{n} more",
        "note_bench_none":   "{name} is not included in the comparison because its data is not available for this period.",
        "note_bench_start":  "{name} data starts in {month}. Its performance is calculated for that period only.",
        "data_note_title":   "Note on data length ({funds})",
        "note_short_period": "**The analysis period is too short ({n} months)**\n\nWith so few monthly data points, results such as the weights and the Sharpe ratio are not reliable. We recommend an earlier start date, for 12 months or more.",
        "note_equal_weight": "{fund}: the minimum weight ({mw}%) is larger than 100 ÷ number of assets ({eq}% for {n} assets), so all assets were weighted equally ({eq}% each).",
        "note_lang_changed": "The language was changed, so the results cannot be shown. Please press \"▶ Run Analysis\" again.",
        "data_note_late_title":   "**{fund}: only part of the analysis period is used**",
        "data_note_late_cause":   "{tickers} of data (analysis period: {period} months).",
        "data_note_late_zero":    "Few months have data for all assets, so when computing the weights, months without data (e.g. before listing) were treated as 0% returns, so the risk and return of such assets are distorted.",
        "data_note_late_lead":    "As a result, the calculations use different periods:",
        "data_note_late_item":    "- **{start}– ({n} months)**: {what}",
        "data_note_late_weights": "this fund's weights (including the efficient frontier chart)",
        "data_note_late_results": "this fund's results (performance table and chart)",
        "data_note_late_both":    "this fund's weights (including the efficient frontier chart) and results (performance table and chart)",
        "data_note_late_end":     "As it is, {benches} and \"{fund}\" cannot be compared over the same period. To compare them, set the start date to {start} or review the assets with short data.",
        "data_note_sep":     ", ",
        "data_note_ticker":  "\"{sym} {name}\" has {n} months",
        "data_note_short": (
            "**{fund}: only part of the analysis period is used**\n\n"
            "{tickers} of data (analysis period: {period} months).\n\n"
            "When computing this fund's weights (including the efficient frontier chart), "
            "**returns and risk for every asset are estimated only from the {risk} months in which "
            "all assets have data (from {start})**. The performance table covers the whole period "
            "({period} months), so the chart and the table will not match.\n\n"
            "You can use the result as it is, but to align the periods we recommend setting the "
            "start date to {start} or comparing without this asset."
        ),
        "data_note_zero": (
            "**{fund}: some assets have short data**\n\n"
            "{tickers} of data (analysis period: {period} months).\n\n"
            "Few months have data for all assets, so months without data (e.g. before listing) "
            "were treated as 0% returns, so the risk and return of such assets are distorted.\n\n"
            "You can use the result as it is, but for a more accurate comparison we recommend "
            "shortening the analysis period or comparing without these assets."
        ),
        "section_comparison_funds": "Comparison Fund (Optional)",
        "comp_fund_hint": "Enter symbols for a comparison fund. It will be optimized with the same process as your main portfolio and shown as a single fund in all charts.",
        "comp_fund_name_label": "Comparison Fund Name",
        "comp_fund_name_placeholder": "e.g. Tech Fund",
        # ── Multi-fund UI ──────────────────────────────────────────────────
        "section_funds":          "📋 Fund Management",
        "fund_list_header":       "Funds",
        "fund_name_label":        "Fund Name",
        "fund_name_placeholder":  "e.g. Tech Fund",
        "fund_symbols_label":     "Holdings",
        "btn_add_fund":           "+ Add Fund",
        "btn_del_fund":           "Delete",
        "btn_cancel":             "Cancel",
        "hint_close_fund":        "Delete this fund",
        "dlg_del_fund_title":     "Delete fund",
        "msg_del_fund_confirm":   "Delete \"{name}\" ({n} confirmed symbols)? This cannot be undone.",
        "fund_default_name":      "Fund",
        "fund_confirmed_count":   "symbols confirmed",
        "fund_chart_style_label": "Chart Color",
        "fund_line_style_label":  "Line Style",
        "fund_tab_empty":         "Please add a fund.",
        "warn_no_funds":          "⚠️ No funds created.",
        "warn_fund_no_confirmed": "⚠️ Some funds have no confirmed symbols: {names}",
        "section_chart_colors": "Chart Style",
        "color_portfolio_label": "Portfolio",
        "color_bench_label": "Benchmark",
        "col_header_series": "Series",
        "col_header_color": "Color",
        "col_header_style": "Line Style",
        "style_solid": "Solid",
        "style_dashed": "Dashed",
        "style_dotted": "Dotted",
        "style_dashdot": "Dash-dot",
        "section_cum_bar":  "Cumulative Return Comparison",
        "desc_cum_bar":     "Total return over the full analysis period, shown as a bar chart.",
        "section_frontier": "Efficient Frontier",
        "label_show_assets": "Show stock points",
        "help_show_assets":  "When off, the stock points are left out of every fund's chart and of the PNGs to download. The results do not change.",
        "label_show_bench":  "Show {names}",
        "help_show_bench":   "Turn off to leave {names} out of both cumulative return charts and of the PNGs to download. The tables and the results do not change.",
        "desc_frontier": (
            "X-axis = risk (volatility), Y-axis = expected return. "
            "Yellow ■ = optimal portfolio. Red dots = assets that experienced large drawdowns."
        ),
        "desc_frontier_no_assets": (
            "X-axis = risk (volatility), Y-axis = expected return. "
            "Yellow ■ = optimal portfolio."
        ),
        "msg_frontier_hidden": (
            "The Efficient Frontier chart is not shown because a minimum weight ({pct}%) is set. "
            "With that constraint the optimal portfolio (yellow ■) does not lie on the frontier curve, "
            "so the chart would be misleading. Set the minimum weight to 0% to see it."
        ),
        "section_cum_line": "Cumulative Return Over Time",
        "desc_cum_line":    "Return evolution from 0% at start date.",
        "col_portfolio":   "Portfolio/Index",
        "col_sharpe":      "Sharpe Ratio",
        "col_ann_return":  "Annual Return",
        "col_ann_risk":    "Annual Risk",
        "col_cum_return":  "Cumulative Return",
        "col_beta":        "Beta",
        "col_var":         "VaR(95%)",
        "col_cvar":        "CVaR(95%)",
        "col_ir":          "Info Ratio",
        "col_ticker_name": "Symbol/Name",
        "col_weight":      "Weight (%)",
        "col_total":       "Total",
        "chart_date":           "Date",
        "chart_cum_ret":        "Cumulative Return (%)",
        "chart_risk":           "Annual Volatility (%)",
        "chart_return":         "Expected Annual Return (%)",
        "chart_weight_pct":     "Weight (%)",
        "chart_frontier_curve": "Efficient Frontier",
        "chart_cml":            "Capital Market Line",
        "chart_optimal":        "Optimal Portfolio",
        "chart_short_term":     "Short-term Asset",
        "chart_high_mdd":       "High Drawdown Asset",
        "chart_short_high_mdd": "Short-term & High Drawdown Asset",
        "chart_asset":          "Asset",
        "chart_series":         "Series",
        "cum_bar_title":  "Cumulative Return Comparison (Portfolio vs Benchmark)",
        "cum_bar_ylabel": "Cumulative Return (%)",
        "ef_title":       "Efficient Frontier",
        "ef_xlabel":      "Annual Volatility (%)",
        "ef_ylabel":      "Expected Annual Return (%)",
        "cum_line_title": "Cumulative Return Over Time",
        "btn_download_png":   "📥 Download Chart (.png)",
        "btn_download_all":   "📦 Download All Files (.zip)",
        "download_xlsx":      "📊 Download Excel",
        "download_json":      "📄 Download JSON",
        "download_extra":     "📎 Supplementary Data (.xlsx)",
        "sheet_input":       "Input",
        "sheet_result":      "Results",
        "col_code":          "Ticker Code",
        "excel_calc_date":   "Calculation Date",
        "excel_opt_type":    "Optimization Type",
        "excel_opt_tangent": "Tangent",
        "excel_opt_fixed":   "Specified weights (no optimization)",
        "excel_opt_min_vol": "Minimum risk (max Sharpe could not be computed)",
        "excel_opt_tangent_rfr0": "Tangent (computed with a 0% risk-free rate)",
        "excel_exp_return":  "Expected Annual Return (estimate)",
        "excel_ann_risk":    "Annual Risk (estimate)",
        "excel_sharpe":      "Sharpe Ratio (estimate)",
        "excel_perf_title":  "Performance Comparison",   # Excel allows 31 characters
        "xl_fund":           "Fund",
        "xl_name":           "Name",
        "xl_input_weight":   "Specified Weight",
        "xl_period":         "Analysis Period",
        "xl_count":          "Assets",
        "xl_window":         "Months Used",
        "xl_weight":         "Weight",
        "xl_n_assets":       "{n} assets",
        "xl_months":         "{start}–{end} ({n} months)",
        "xl_note_estimate":  "* The three (estimate) columns are the values used to set the weights, not results. When you report results, use the values in \"Performance Comparison\".",
        "xl_notes":          "Notes",
        "xl_note_missing":   "Left out: no price data (possibly delisted)",
        "xl_note_zero":      "0% (not invested)",
        "xl_note_short":     "Only {n} months of data (analysis period: {p} months)",
        "xl_note_reweighted": "The specified weights were rescaled so that the remaining stocks add up to 100%",
        "xl_note_zero_filled": "Few months have data for every stock, so months without data were counted as a 0% return",
        "xl_note_equal":     "The minimum weight is above 100 ÷ the number of stocks, so every stock got the same weight",
        "xl_note_perf1":     "* This table shows how the portfolio actually performed over the analysis period with these weights.",
        "xl_note_perf2":     "* Use these values when reporting performance.",
        "sup_sheet_stocks":  "Performance by Stock",
        "sup_sheet_months":  "Monthly Values",
        "sup_funds":         "Funds and indices",
        "sup_fund_stocks":   "{fund}: performance by stock",
        "sup_month":         "Month",
        "sup_note_actual":   "* Actual performance over the analysis period with these weights, calculated from monthly prices (adjusted for dividends and splits).",
        "sup_note_same":     "* Calculated in the same way as the performance comparison table.",
        "sup_note_zero":     "* Grey rows are stocks with a weight of 0%.",
        "sup_note_base":     "* The end of the first month is 100. For example, 150 means a gain of 50% since then.",
        "sup_note_late":     "* For stocks listed during the period, the first month with data is 100.",
        "sup_note_adjusted": "* Adjusted for dividends and splits, so the values differ from the actual share prices. The last month runs to the day before the end date.",
        "js_input":          "Input",
        "js_output":         "Output",
        "js_percent":        "{name} (%)",
        "js_colon":          ": ",
        "js_funds":          "Funds",
        "js_stocks":         "Stocks",
        "js_mode":           "How the weights are set",
        "js_mode_auto":      "Calculated automatically",
        "js_mode_given":     "Specified weights",
        "js_estimate":       "Estimates (used to set the weights, not results)",
        "js_exp_return":     "Expected Annual Return",
        "js_performance":    "Performance comparison (actual performance with these weights)",
        "js_by_stock":       "Performance by stock (actual)",
        "js_months":         "Monthly values (end of the first month = 100)",
        "js_dropped":        "Funds left out of the results (no price data)",
    },
}


def get_text(key: str, lang: str = "JP") -> str:
    """Return translated string. Falls back to key name if not found."""
    return _L.get(lang, _L["JP"]).get(key, key)
