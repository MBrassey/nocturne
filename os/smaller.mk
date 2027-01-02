# Made by tools/smaller.py: with these options of the compiler each of these files is smallest. For those that need not be fast.
SMALLER_adc = -fno-move-loop-invariants
SMALLER_alarm = -fno-cse-follow-jumps -fno-schedule-insns2
SMALLER_alarmsapp = -fipa-pta -fira-algorithm=priority -fno-if-conversion -fno-ipa-bit-cp -fno-lra-remat -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-ch -fno-tree-dce -fno-tree-dse -fno-tree-forwprop \
	-fno-tree-loop-im -fno-tree-pre -fno-tree-tail-merge
SMALLER_app = -fno-cse-follow-jumps -fno-if-conversion2 -fno-optimize-sibling-calls -fno-tree-dce -fno-tree-dominator-opts
SMALLER_bigapp = -finline-stringops -fira-algorithm=priority -fno-forward-propagate -fno-if-conversion -fno-ipa-modref -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-section-anchors -fno-split-wide-types -fno-thread-jumps -fno-tree-dominator-opts \
	-fno-tree-forwprop -fno-tree-loop-im -fno-tree-sink -fno-tree-tail-merge -fno-tree-vrp -fschedule-fusion
SMALLER_bookcover = -fno-optimize-sibling-calls -fno-tree-tail-merge
SMALLER_books = -fno-forward-propagate -fno-guess-branch-probability -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls \
	-fno-schedule-insns2 -fno-section-anchors -fno-ssa-phiopt -fno-tree-bit-ccp -fno-tree-ch -fno-tree-copy-prop -fno-tree-cselim -fno-tree-pta -fno-tree-sink \
	-fno-tree-sra -fno-tree-tail-merge -fno-tree-ter -fno-tree-vrp
SMALLER_bookshelf = -fno-caller-saves -fno-guess-branch-probability -fno-if-conversion -fno-move-loop-invariants -fno-schedule-insns2 \
	-fno-tree-dominator-opts
SMALLER_bt = -fno-auto-inc-dec -fno-forward-propagate -fno-if-conversion -fno-inline-functions-called-once -fno-ipa-cp -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-coalesce-vars -fno-tree-dominator-opts -fno-tree-fre \
	-fno-tree-loop-optimize -fno-tree-sink
SMALLER_bt_hw = -fira-algorithm=priority -fno-inline-functions-called-once -fno-tree-loop-im
SMALLER_capital = -fno-inline-functions-called-once -fno-ivopts -fno-move-loop-invariants -fno-schedule-insns2
SMALLER_chargeapp = -fira-algorithm=priority -fno-expensive-optimizations -fno-if-conversion -fno-inline-small-functions -fno-ipa-cp \
	-fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-dce -fno-tree-dominator-opts -fno-tree-forwprop \
	-fno-tree-fre -fno-tree-loop-im -fno-tree-loop-ivcanon -fno-tree-scev-cprop -fno-tree-tail-merge
SMALLER_chime = -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-scev-cprop -fno-tree-sink -fno-tree-vrp
SMALLER_clipapp = -fno-caller-saves -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-partial-inlining -fno-reorder-blocks \
	-fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-ccp -fno-tree-dce -fno-tree-forwprop -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-pre -fno-tree-sink \
	-fschedule-fusion
SMALLER_clockapp = -fipa-vrp -fno-auto-inc-dec -fno-caller-saves -fno-forward-propagate -fno-guess-branch-probability -fno-if-conversion -fno-ipa-bit-cp \
	-fno-ipa-modref -fno-ipa-sra -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt \
	-fno-tree-bit-ccp -fno-tree-ch -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-vrp -fschedule-insns
SMALLER_coverfind = -fira-algorithm=priority -fno-tree-dominator-opts -fno-tree-loop-im
SMALLER_coverjpeg = -fipa-cp-clone -fira-algorithm=priority -fno-caller-saves -fno-guess-branch-probability -fno-if-conversion -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-forwprop -fno-tree-fre -fno-tree-loop-im -fno-tree-scev-cprop -fno-tree-sink \
	-fno-tree-slsr -fno-tree-tail-merge -fno-tree-ter
SMALLER_covers = -fno-code-hoisting -fno-forward-propagate -fno-guess-branch-probability -fno-move-loop-invariants -fno-schedule-insns2 -fno-thread-jumps \
	-fno-tree-ch -fno-tree-dce -fno-tree-forwprop -fno-tree-loop-optimize -fno-tree-sink
SMALLER_crash = -fno-tree-loop-optimize
SMALLER_diskio = -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-reassoc -fno-tree-tail-merge \
	-fno-tree-ter
SMALLER_epubapp = -fira-loop-pressure -fno-forward-propagate -fno-guess-branch-probability -fno-inline-small-functions -fno-optimize-sibling-calls \
	-fno-reorder-blocks -fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-tail-merge
SMALLER_filejob = -fno-caller-saves -fno-guess-branch-probability -fno-hoist-adjacent-loads -fno-if-conversion -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-coalesce-vars -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-tail-merge \
	-fno-tree-ter
SMALLER_fs = -fno-if-conversion -fno-inline-small-functions -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-section-anchors \
	-fno-ssa-phiopt -fno-tree-coalesce-vars -fno-tree-dce -fno-tree-dominator-opts -fno-tree-fre -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-reassoc
SMALLER_glyphs = -fipa-vrp -fno-expensive-optimizations -fno-forward-propagate -fno-if-conversion -fno-inline-functions-called-once -fno-ipa-modref \
	-fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-ccp -fno-tree-coalesce-vars \
	-fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-fre -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-reassoc -fno-tree-sink
SMALLER_guard = -fno-thread-jumps -fno-tree-forwprop
SMALLER_keys = -fipa-vrp -fno-if-conversion -fno-move-loop-invariants -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-coalesce-vars \
	-fno-tree-forwprop -fno-tree-loop-optimize -fno-tree-tail-merge -fno-tree-vrp
SMALLER_lang = -fira-algorithm=priority -fno-expensive-optimizations -fno-forward-propagate -fno-if-conversion -fno-inline-functions-called-once \
	-fno-move-loop-invariants -fno-reorder-blocks -fno-tree-ccp -fno-tree-dce
SMALLER_libapp = -finline-stringops -fipa-pta -fira-algorithm=priority -fno-forward-propagate -fno-guess-branch-probability -fno-if-conversion \
	-fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-section-anchors -fno-ssa-phiopt -fno-thread-jumps \
	-fno-tree-forwprop -fno-tree-loop-im -fno-tree-tail-merge
SMALLER_library = -fno-auto-inc-dec -fno-caller-saves -fno-cse-follow-jumps -fno-dce -fno-if-conversion -fno-inline-functions-called-once -fno-ipa-cp \
	-fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-dce -fno-tree-dominator-opts -fno-tree-fre \
	-fno-tree-loop-im -fno-tree-loop-ivcanon -fno-tree-slsr -fno-tree-tail-merge
SMALLER_liquidapp = -fira-algorithm=priority -fno-caller-saves -fno-expensive-optimizations -fno-forward-propagate -fno-if-conversion \
	-fno-inline-small-functions -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-bit-ccp -fno-tree-dce \
	-fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-fre -fno-tree-loop-im -fno-tree-loop-ivcanon -fno-tree-reassoc -fno-tree-scev-cprop \
	-fno-tree-tail-merge
SMALLER_lists = -fipa-vrp -fno-cse-follow-jumps -fno-guess-branch-probability -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-tree-dce \
	-fno-tree-dominator-opts -fno-tree-loop-optimize -fno-tree-reassoc -fno-tree-sink
SMALLER_load = -fno-gcse -fno-move-loop-invariants -fno-schedule-insns2 -fno-tree-sra
SMALLER_lyrics = -fno-ipa-modref -fno-move-loop-invariants -fno-reorder-blocks
SMALLER_memos = -fipa-vrp -fno-auto-inc-dec -fno-forward-propagate -fno-ipa-cp -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 \
	-fno-tree-ch -fno-tree-copy-prop -fno-tree-loop-im -fno-tree-pre
SMALLER_nand = -fira-region=all -fno-caller-saves -fno-if-conversion -fno-ipa-cp -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-partial-inlining \
	-fno-schedule-insns2 -fno-tree-ch -fno-tree-loop-im -fno-tree-loop-ivcanon -fno-tree-pre -fno-tree-tail-merge
SMALLER_photos = -fira-loop-pressure -fno-forward-propagate -fno-guess-branch-probability -fno-inline-small-functions -fno-optimize-sibling-calls \
	-fno-reorder-blocks -fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-tail-merge
SMALLER_places = -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-tree-loop-optimize -frename-registers
SMALLER_player = -fira-algorithm=priority -fno-caller-saves -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 \
	-fno-tree-ccp -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-fre -fno-tree-loop-im -fno-tree-sink -fno-tree-sra -fno-tree-tail-merge
SMALLER_power = -fno-cse-follow-jumps -fno-move-loop-invariants
SMALLER_powermenu = -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt \
	-fno-tree-dominator-opts -fno-tree-loop-optimize
SMALLER_radioapp = -fno-caller-saves -fno-if-conversion -fno-inline-small-functions -fno-move-loop-invariants -fno-optimize-sibling-calls \
	-fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-loop-im
SMALLER_recapp = -fno-forward-propagate -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 \
	-fno-ssa-phiopt -fno-tree-dce -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-pre -fno-tree-vrp
SMALLER_recorder = -fno-dce -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-partial-inlining -fno-schedule-insns2 \
	-fno-ssa-phiopt -fno-tree-dce -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-loop-im -fno-tree-vrp
SMALLER_recovery = -fno-tree-loop-optimize
SMALLER_room = -fno-dce -fno-if-conversion -fno-inline-functions-called-once -fno-ipa-pure-const -fno-schedule-insns2 -fno-toplevel-reorder \
	-fno-tree-forwprop -fno-tree-sink
SMALLER_route = -fipa-vrp -fno-expensive-optimizations -fno-schedule-insns2 -fno-tree-dominator-opts
SMALLER_sd = -fno-inline-functions-called-once -fno-move-loop-invariants -fno-schedule-insns2 -fno-tree-ch -fno-tree-dce -fno-tree-dominator-opts \
	-fno-tree-forwprop -fno-tree-loop-im
SMALLER_settings = -fno-move-loop-invariants -fno-schedule-insns2 -fno-thread-jumps
SMALLER_shelf = -fno-caller-saves -fno-guess-branch-probability -fno-if-conversion -fno-move-loop-invariants -fno-schedule-insns2 -fno-tree-dominator-opts
SMALLER_shell = -fipa-vrp -fno-auto-inc-dec -fno-caller-saves -fno-forward-propagate -fno-if-conversion -fno-inline-small-functions -fno-ipa-modref \
	-fno-ipa-sra -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-dce \
	-fno-tree-dominator-opts -fno-tree-fre -fno-tree-loop-im -fno-tree-sra -fno-tree-ter -fschedule-insns
SMALLER_speed = -fno-schedule-insns2 -fno-thread-jumps
SMALLER_steps = -fno-schedule-insns2 -fno-tree-loop-optimize -fno-tree-ter
SMALLER_stepsapp = -fno-caller-saves -fno-expensive-optimizations -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks \
	-fno-schedule-insns2 -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-fre -fno-tree-loop-im -fno-tree-loop-optimize -fno-tree-sra
SMALLER_style = -fipa-vrp -fira-algorithm=priority -fno-gcse -fno-guess-branch-probability -fno-move-loop-invariants -fno-optimize-sibling-calls \
	-fno-schedule-insns2 -fno-section-anchors -fno-tree-pta -fno-tree-tail-merge
SMALLER_tags = -fno-auto-inc-dec -fno-code-hoisting -fno-cse-follow-jumps -fno-forward-propagate -fno-if-conversion -fno-move-loop-invariants \
	-fno-optimize-sibling-calls -fno-schedule-insns2 -fno-tree-ch -fno-tree-coalesce-vars -fno-tree-dominator-opts -fno-tree-loop-optimize
SMALLER_tapes = -fno-expensive-optimizations
SMALLER_tempo = -fira-algorithm=priority -fno-cse-follow-jumps -fno-if-conversion -fno-schedule-insns2 -fno-tree-dominator-opts
SMALLER_turned = -fno-if-conversion2
SMALLER_ui = -fno-if-conversion -fno-move-loop-invariants -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-loop-im -fno-tree-vrp
SMALLER_usbapp = -fno-caller-saves -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 \
	-fno-thread-jumps -fno-tree-dominator-opts -fno-tree-fre -fno-tree-loop-im -fno-tree-loop-ivcanon -fno-tree-pre -fno-tree-sink -fno-tree-tail-merge \
	-fno-tree-ter
SMALLER_usbdev = -fno-early-inlining -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-schedule-insns2 -fno-ssa-phiopt \
	-fno-tree-forwprop -fno-tree-loop-optimize -fno-tree-tail-merge
SMALLER_usbdisk = -fira-region=all -fno-caller-saves -fno-if-conversion -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks \
	-fno-schedule-insns2 -fno-section-anchors -fno-tree-dce -fno-tree-dominator-opts -fno-tree-forwprop -fno-tree-loop-ivcanon -fno-tree-ter
SMALLER_videos = -fno-if-conversion -fno-schedule-insns2 -fno-ssa-phiopt -fno-tree-dominator-opts -fno-tree-loop-im -fno-tree-pta
SMALLER_wires = -fno-inline-functions-called-once -fno-move-loop-invariants -fno-optimize-sibling-calls -fno-reorder-blocks -fno-schedule-insns2 -fno-tree-ch
