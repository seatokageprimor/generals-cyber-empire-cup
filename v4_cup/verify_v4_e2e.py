#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_v4_e2e.py — BP Draft Cup v4 / v4.1 永久全自動端到端驗證腳本

每次修改 v4/v4_web/ 後執行一次：
  python v4/verify_v4_e2e.py

檢查項目：
  1. JS 語法檢查 (node --check)
  2. HTML/UI 衛生檢查 (零舊殘留、靜默 404 不 alert、G5/互換鎖定/二次確認齊全)
  3. Node vm 沙盒真實執行 boot() + draft_1 渲染 16 張卡 + swap 鎖定 + G5 紅方解鎖
  4. HTTP E2E: v4.1 裁判純觀戰模式全流程 (create -> join*2 -> spec dedup -> start ->
     pick_side -> map_bp_1 -> draft_1 -> map_bp_2 -> map_disrupt(reroll+swap) ->
     draft_2 -> 20% revealed -> swap_open -> swap_lock -> swap_blind)
  5. HTTP E2E: Solo 本機雙控模式 (跳過 lobby 直入 map_bp_1、藍紅 token 雙控)
  6. /api/history 與 v3.1 :3195 健康檢查 + 自動清理測試房
"""
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:3196"
V3_BASE = "http://127.0.0.1:3195"
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v4_web", "rooms_state.json")


def req(base: str, path: str, method: str = "GET", data=None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    r = urllib.request.Request(
        base + path, data=body, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def check_html_and_js():
    html = urllib.request.urlopen(BASE + "/", timeout=8).read().decode("utf-8")
    js = re.search(r"<script>([\s\S]*)</script>", html).group(1)

    # 1. JS syntax
    tmp_js = os.path.join(tempfile.gettempdir(), "v4_e2e_check.js")
    with open(tmp_js, "w", encoding="utf-8") as f:
        f.write(js)
    r = subprocess.run(["node", "--check", tmp_js], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"node --check failed:\n{r.stderr}")
    print("[PASS] 1. JS syntax (node --check)")

    # 2. UI hygiene
    for bad in ["藍重設", "紅重設", "進入盲排 & 盲 Ban", "複製 AI 連線", 'id="btnMaskBlue"', 'id="btnMaskRed"']:
        assert bad not in html, f"Found stale UI string: {bad}"
    for id_name in ["banSlotBlueWrap", "banSlotRedWrap", "soloBlindBanWrap", "soloTwoSwapsWrap"]:
        assert f'id="{id_name}"' in html and "hidden" in html.split(f'id="{id_name}"')[1][:45], f"{id_name} should be hidden"
    assert 'id="roomVsBox"' in html and "複製 P2" in html, "Missing roomVsBox or 複製 P2"
    pr_block = js[js.index("pollRoom = async function()"):js.index("(async function v4Boot()")]
    assert "r.status === 404" in pr_block and "clearRoomSession()" in pr_block and "alert(" not in pr_block
    for req_kw in [
        "buildSummary = function()", "updateSeriesBanner = function()", "copyGameIntroForAi = function()", "copyBoardForAi = function()", "BOT_TITLES[b.name] = b.title;",
        "v4BaseOrder", "v4SwapDiff", "v4JustSwapped",
        "canSwapNow", "renderG5SlotRow", "v4EnterG5Pick", "v4_g5_ready_",
        "all4Seen", "maxVisible", "seriesData.matches.length < 5",
        "v4TryGoStage", "v4MaxStageUnlocked", "enterSoloMode = async function()",
    ]:
        assert req_kw in js, f"Missing required JS hook: {req_kw}"
    print("[PASS] 2. HTML hygiene, silent 404, anti-spoiler & guards")

    # 3. Node vm sandbox execution
    runner = os.path.join(tempfile.gettempdir(), "v4_e2e_vm.js")
    with open(runner, "w", encoding="utf-8") as f:
        f.write(r"""
const fs = require('fs'); const vm = require('vm');
const code = fs.readFileSync(process.argv[2], 'utf8');
const els = {};
const mkEl = (id) => {
  if (!els[id]) els[id] = {
    id, innerHTML:'', textContent:'', value:'', className:'', width:0, height:0, style:{ cssText:'' },
    classList:{ add(){}, remove(){}, toggle(){}, contains(){return false;} },
    getContext(){ return { clearRect(){}, fillRect(){}, strokeRect(){}, fillText(){}, beginPath(){}, moveTo(){}, lineTo(){}, stroke(){}, createLinearGradient(){return {addColorStop(){}};}, textAlign:'', textBaseline:'', font:'', fillStyle:'', strokeStyle:'', lineWidth:1 }; },
    addEventListener(){}, setAttribute(){}, appendChild(){}, querySelector(){return mkEl('q');}, querySelectorAll(){return [];}, offsetWidth:0,
  };
  return els[id];
};
const roster = Array.from({length:16}, (_,i)=>({name:'bot_'+i,title:'角'+i,avatar:'/avatars/a.jpg',home:['rush_open'],weak:['choke_fort']}));
const sandbox = {
  console, setTimeout, clearTimeout, setInterval, clearInterval, Promise, JSON, Math, Date, Object, Array, Set, Map, Number, String, Boolean, Error, RegExp, URLSearchParams, encodeURIComponent,
  window: null, addEventListener(){},
  AudioContext: function(){ this.currentTime=0; this.state='suspended'; this.resume=()=>Promise.resolve(); this.createGain=()=>({gain:{setValueAtTime(){},linearRampToValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}}); this.createConvolver=()=>({buffer:null,connect(){}}); this.sampleRate=44100; this.createBuffer=()=>({getChannelData:()=>new Float32Array(10)}); },
  document: { body: mkEl('body'), getElementById: mkEl, querySelector:()=>mkEl('q'), querySelectorAll:()=>[], addEventListener(){}, createElement:()=>mkEl('dyn') },
  location: { search:'', origin:'http://127.0.0.1:3196', host:'127.0.0.1:3196' },
  localStorage: { getItem:()=>null, setItem(){}, removeItem(){} },
  navigator: { clipboard:{ writeText(){} } },
  confirm: () => true, alert: (m) => { throw new Error('UNEXPECTED ALERT: ' + m); },
  fetch: async () => ({ ok:true, status:200, json: async () => ({ version:'v4', roster, map_types:[{id:'rush_open',label:'開闊快攻'},{id:'choke_fort',label:'山脈狹口'}], bp_steps:[] }) }),
};
sandbox.window = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(code, ctx, { timeout: 3000 });
setTimeout(() => {
  // Stage 2: 16 cards
  vm.runInContext(`
    V4_STATE = {
      phase:'draft_1', role:'Blue', bp_idx:4, bp_total:20, enable_v41:true,
      turn:{stage:'draft_1', side:'Blue', kind:'ban'},
      map_slots:{'1':{primary:'rush_open',secondary:'choke_fort'},'2':{primary:null,secondary:null},'3':{primary:null,secondary:null},'4':{primary:null,secondary:null}},
      draft:{Blue:{bans:[],picks:[]}, Red:{bans:[],picks:[]}},
    };
    goStage(2); v4RenderDraft();
  `, ctx);
  const c16 = ((els['tierContainer'].innerHTML).match(/class="bot-card/g) || []).length;
  if (c16 !== 16) throw new Error('Stage 2 expected 16 cards, got ' + c16);

  // Stage 3 G5 Solo: Blue locked -> Red unlocked
  vm.runInContext(`
    ROOM = { room_id:'TEST', is_solo:true, role:'Blue', token:'b', blue_token:'b', red_token:'r' };
    V4_STATE = {
      phase:'g5_blind_pick', role:'Blue', enable_v41:true, turn:null,
      map_slots:{'1':{primary:'rush_open',secondary:'choke_fort'},'2':{primary:'rush_open',secondary:'choke_fort'},'3':{primary:'rush_open',secondary:'choke_fort'},'4':{primary:'rush_open',secondary:'choke_fort'}},
      draft:{Blue:{bans:[],picks:['bot_0','bot_1','bot_2','bot_3']}, Red:{bans:[],picks:['bot_4','bot_5','bot_6','bot_7']}},
      swap_open:{Blue:['bot_0','bot_1','bot_2','bot_3'], Red:['bot_4','bot_5','bot_6','bot_7']},
      swap_lock:{Blue:1, Red:1},
      swap_blind:{Blue:['bot_0','bot_1','bot_2','bot_3'], Red:['bot_4','bot_5','bot_6','bot_7']},
      g5_pick:{Blue:'bot_0', Red:null, Blue_locked:true, Red_locked:false},
    };
    v4RenderOrders();
  `, ctx);
  if (!els['btnV4G5Submit'].textContent.includes('紅方')) {
    throw new Error('Solo G5 should switch to Red after Blue locked, got: ' + els['btnV4G5Submit'].textContent);
  }
  if (!els['orderBlue'].innerHTML.includes('G5')) {
    throw new Error('Missing G5 5th slot row in orderBlue');
  }
  const g5Cards = ((els['v4G5Grid'].innerHTML).match(/class="bot-card/g) || []).length;
  if (g5Cards !== 8) {
    throw new Error('G5 blind pick expected 8 cards (4+4 picked), got ' + g5Cards);
  }
  console.log('[PASS] 3. Node vm sandbox (boot + 16 cards + Solo G5 Red unlock + G5 5th row + 8-pick grid)');
}, 60);
""")
    r2 = subprocess.run(["node", runner, tmp_js], capture_output=True, text=True)
    os.remove(tmp_js)
    os.remove(runner)
    if r2.returncode != 0:
        raise AssertionError(f"VM test failed:\n{r2.stdout}\n{r2.stderr}")
    print(r2.stdout.strip())


def check_http_e2e():
    created_rids = []
    try:
        _, init = req(BASE, "/api/init")
        roster = [x["name"] for x in init["roster"]]
        assert len(roster) == 16

        # 4. v4.1 referee room full BP + disrupt + swap_open -> swap_lock -> swap_blind
        code, c = req(BASE, "/api/room/create", "POST", {"nick": "E2E_Ref", "host_plays": False, "enable_v41": True, "seed": 314159})
        assert code == 200 and c["enable_v41"] is True
        rid, htok, p1tok, p2tok = c["room_id"], c["host_token"], c["p1_token"], c["p2_token"]
        created_rids.append(rid)

        assert req(BASE, "/api/room/start", "POST", {"room_id": rid, "token": htok})[0] == 400
        assert req(BASE, "/api/room/join", "POST", {"room_id": rid, "nick": "A", "token": p1tok})[0] == 200
        assert req(BASE, "/api/room/join", "POST", {"room_id": rid, "nick": "B", "token": p2tok})[0] == 200
        req(BASE, "/api/room/join", "POST", {"room_id": rid, "nick": "Spec", "role": "spectator"})
        _, sp = req(BASE, "/api/room/join", "POST", {"room_id": rid, "nick": "Spec", "role": "spectator"})
        assert sp["state"]["spectators"] == 1

        assert req(BASE, "/api/room/start", "POST", {"room_id": rid, "token": p1tok})[0] == 403
        _, st = req(BASE, "/api/room/start", "POST", {"room_id": rid, "token": htok})
        cw_tok = p1tok if st["coin_winner"] == "p1" else p2tok
        ot_tok = p2tok if cw_tok == p1tok else p1tok
        assert req(BASE, "/api/room/pick_side", "POST", {"room_id": rid, "token": htok, "side": "Blue"})[0] == 403
        # v4.1: 1 random system-locked primary BEFORE map_bp_1
        req(BASE, "/api/room/pick_side", "POST", {"room_id": rid, "token": cw_tok, "side": "Blue"})
        btok, rtok = cw_tok, ot_tok
        _, st = req(BASE, f"/api/room/state?room_id={rid}&token={btok}")
        sys_p1 = [m for m in ("1", "2", "3", "4") if st["map_slots"][m]["primary"] is not None]
        assert len(sys_p1) == 1 and st["map_slots"][sys_p1[0]]["primary_by"] == "System", st["map_slots"]
        sys_m1 = sys_p1[0]
        # Players cannot overwrite the system-locked primary
        assert req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": btok, "match_num": int(sys_m1), "map_type": "choke_fort"})[0] == 400

        # map_bp_1: B primary -> R primary -> R secondary -> B secondary
        free_p = [m for m in ("1", "2", "3", "4") if st["map_slots"][m]["primary"] is None]
        assert len(free_p) == 3
        m_bp, m_rp = free_p[0], free_p[1]
        req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": btok, "match_num": int(m_bp), "map_type": "choke_fort"})
        req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": rtok, "match_num": int(m_rp), "map_type": "rush_open"})
        # same-match primary == secondary must be rejected
        assert req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": rtok, "match_num": int(m_rp), "map_type": "rush_open"})[0] == 400
        req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": rtok, "match_num": int(m_bp), "map_type": "standard"})
        _, st = req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": btok, "match_num": int(m_rp), "map_type": "macro_rich"})
        assert st["phase"] == "draft_1"
        assert sum(1 for m in ("1","2","3","4") if st["map_slots"][m]["primary"]) == 3
        assert sum(1 for m in ("1","2","3","4") if st["map_slots"][m]["secondary"]) == 2

        for tok, bot in [(btok, roster[0]), (rtok, roster[1]), (btok, roster[2]), (rtok, roster[3]), (rtok, roster[4]), (btok, roster[5])]:
            _, st = req(BASE, "/api/room/draft", "POST", {"room_id": rid, "token": tok, "bot_name": bot})
        assert st["phase"] == "map_bp_2"
        # Entering map_bp_2 MUST auto-fill the remaining 1 random primary slot (now 4 primaries, 2 empty secondaries)
        assert sum(1 for m in ("1","2","3","4") if st["map_slots"][m]["primary"]) == 4, st["map_slots"]
        free_s = [m for m in ("1", "2", "3", "4") if st["map_slots"][m]["secondary"] is None]
        assert len(free_s) == 2

        # map_bp_2: R secondary -> B secondary (per-player duplicate terrain still rejected!)
        assert req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": rtok, "match_num": int(free_s[0]), "map_type": "standard"})[0] == 400
        r_pick_s = "macro_wide" if st["map_slots"][free_s[0]]["primary"] != "macro_wide" else "choke_fort"
        req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": rtok, "match_num": int(free_s[0]), "map_type": r_pick_s})
        b_pick_s = "rush_open" if st["map_slots"][free_s[1]]["primary"] != "rush_open" else "standard"
        _, st = req(BASE, "/api/room/map_bp", "POST", {"room_id": rid, "token": btok, "match_num": int(free_s[1]), "map_type": b_pick_s})
        assert st["phase"] == "map_disrupt"
        assert st["weights_revealed"] is False, "weights should not be revealed until AFTER map_disrupt!"

        # Simultaneous blind map_disrupt targeting the INITIAL SYSTEM-LOCKED PRIMARY!
        _, st1 = req(BASE, "/api/room/map_disrupt", "POST", {"room_id": rid, "token": rtok, "action": "reroll", "match_num": int(sys_m1), "slot": "primary"})
        assert st1["phase"] == "map_disrupt" and st1["map_disrupt"]["Red_locked"] is True and st1["map_disrupt"]["Blue_locked"] is False
        _, bview = req(BASE, f"/api/room/state?room_id={rid}&token={btok}")
        assert bview["map_disrupt"]["Red"] is None, "Opponent map_disrupt must be hidden until both lock!"
        _, st = req(BASE, "/api/room/map_disrupt", "POST", {"room_id": rid, "token": btok, "action": "swap_ps", "match_num": int(sys_m1)})
        assert st["phase"] == "draft_2" and len(st["disrupt_log"]) == 2
        assert st["weights_revealed"] is True, "ALL maps & weights MUST be revealed immediately after map_disrupt!"
        for i in range(1, 5):
            sl = st["map_slots"][str(i)]
            assert sl["primary"] and sl["secondary"] and sl["primary"] != sl["secondary"]
            assert sl.get("weights"), f"M{i} missing weights after map_disrupt!"

        for tok, bot in [(rtok, roster[6]), (btok, roster[7]), (rtok, roster[8]), (btok, roster[9]), (btok, roster[10]), (rtok, roster[11])]:
            _, st = req(BASE, "/api/room/draft", "POST", {"room_id": rid, "token": tok, "bot_name": bot})
        assert st["phase"] == "swap_open" and st["weights_revealed"] is True

        # Swap guards: distance > 1 must be rejected!
        b_picks = list(st["draft"]["Blue"]["picks"])
        r_picks = list(st["draft"]["Red"]["picks"])
        assert req(BASE, "/api/room/submit_open_swap", "POST", {"room_id": rid, "token": btok, "order": [b_picks[1], b_picks[2], b_picks[3], b_picks[0]]})[0] == 400
        req(BASE, "/api/room/submit_open_swap", "POST", {"room_id": rid, "token": btok, "order": [b_picks[1], b_picks[0], b_picks[2], b_picks[3]]})
        _, st = req(BASE, "/api/room/submit_open_swap", "POST", {"room_id": rid, "token": rtok, "order": r_picks})
        assert st["phase"] == "swap_lock"

        req(BASE, "/api/room/submit_lock", "POST", {"room_id": rid, "token": btok, "lock_slot": 1})
        _, st = req(BASE, "/api/room/submit_lock", "POST", {"room_id": rid, "token": rtok, "lock_slot": 3})
        assert st["phase"] == "swap_blind"
        print("[PASS] 4. v4.1 referee E2E (spec dedup, BP, disrupt, swap distance guard, lock)")

        # 5. Solo dual-control create & immediate map_bp
        code, sc = req(BASE, "/api/room/create", "POST", {"nick": "E2E_Solo", "solo": True, "enable_v41": True})
        assert code == 200 and sc["solo"] is True and sc["state"]["phase"] == "map_bp_1"
        created_rids.append(sc["room_id"])
        assert req(BASE, "/api/room/map_bp", "POST", {"room_id": sc["room_id"], "token": sc["blue_token"], "match_num": 1, "map_type": "choke_fort"})[0] == 200
        assert req(BASE, "/api/room/map_bp", "POST", {"room_id": sc["room_id"], "token": sc["red_token"], "match_num": 2, "map_type": "rush_open"})[0] == 200
        print("[PASS] 5. Solo dual-control create & Blue/Red turns")

        # 6. /api/history & v3.1 :3195 untouched
        code, hist = req(BASE, "/api/history")
        assert code == 200 and "items" in hist
        code, v3 = req(V3_BASE, "/api/init")
        assert code == 200 and "tiers" in v3
        print("[PASS] 6. /api/history & v3.1 :3195 untouched")
    finally:
        if created_rids and os.path.isfile(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                snap = json.load(f)
            for rid in created_rids:
                snap.pop(rid, None)
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    check_html_and_js()
    check_http_e2e()
    print("\nALL V4 / V4.1 E2E CHECKS PASSED 100%!")
