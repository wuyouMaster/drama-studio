"""Fictional Tide Line production bible. The first two location codes cue the frame pair."""


def resources(t):
    # Code, reference stills, display name, description, continuity.
    return [
        (
            "C01",
            "window",
            t("许岚", "Lan Xu"),
            t(
                "十年后第一次坐车回乡。",
                "Returning home for the first time in ten years.",
            ),
            t("靠海一侧落座。", "Seats herself on the seaward side."),
        ),
        (
            "C02",
            "",
            t("站长", "Stationmaster"),
            t("值完今晚的班就退休。", "Retiring after this shift."),
            t("怀表挂在左胸。", "Watch in left breast pocket."),
        ),
        (
            "C03",
            "",
            t("列车员", "Conductor"),
            t("跑了二十年海岸线。", "Twenty years on the coastal line."),
            t("右手持票钳。", "Ticket punch in right hand."),
        ),
        (
            "C04",
            "",
            t("邮差", "Postman"),
            t("替老友保管一封信。", "Holds a letter for an old friend."),
            t("帆布包斜挎。", "Canvas bag across the shoulder."),
        ),
        (
            "C05",
            "",
            t("守塔人", "Keeper"),
            t(
                "接替许岚的父亲看守旧塔。",
                "Took over the lighthouse from Lan’s father.",
            ),
            t("深蓝旧工装。", "Faded navy overalls."),
        ),
        (
            "S01",
            "station train",
            t("南湾站台", "South Bay station"),
            t("雨停后的空站台。", "An empty platform after rain."),
            t("车头朝西。", "The engine faces west."),
        ),
        (
            "S02",
            "train lighthouse tunnel",
            t("沿海铁路", "Coastal railway"),
            t(
                "旧线沿海崖向西，过弯就能看到灯塔。",
                "The line follows the cliffs west. The lighthouse appears at the bend.",
            ),
            t(
                "红白车身，车窗透出暖黄灯光。",
                "Keep the red and cream livery and warm window lights.",
            ),
        ),
        (
            "S03",
            "window train",
            t("末班车厢", "Train carriage"),
            t("靠窗的许岚映在玻璃上。", "Lan’s reflection in the glass."),
            t("窗上残留雨痕。", "Keep streaks of rain on the window."),
        ),
        (
            "S04",
            "tunnel train",
            t("海岬隧道", "Cape tunnel"),
            t("旧隧道尽头透出微光。", "Light at the mouth of an old tunnel."),
            t("入洞后压暗窗外。", "Dim the view as the train enters."),
        ),
        (
            "S05",
            "lighthouse train",
            t("白石灯塔", "White Rock Light"),
            t("礁石上的老灯塔。", "An old lighthouse on the rocks."),
            t("灯号一长两短。", "One long flash and two short."),
        ),
        (
            "S06",
            "port lighthouse",
            t("旧渔港", "Fishing harbor"),
            t("码头尽头的渔船。", "Boats at the end of the pier."),
            t("塔在港口西边。", "Tower west of the harbor."),
        ),
        (
            "D01",
            "",
            t("车票", "Ticket"),
            t("十年前的返程票。", "A ten-year-old return ticket."),
            t("右下角有缺口。", "Notch at bottom right."),
        ),
        (
            "D02",
            "",
            t("信封", "Envelope"),
            t("寄给许岚的家书。", "A letter home to Lan."),
            t("邮戳与车票同日。", "Postmark matches ticket date."),
        ),
        (
            "D03",
            "",
            t("怀表", "Watch"),
            t("站长的银怀表。", "The stationmaster’s silver watch."),
            t("表盖上刻了浪花。", "Wave engraved on the lid."),
        ),
        (
            "D04",
            "",
            t("红围巾", "Scarf"),
            t("父亲用来迎车的信号。", "Her father’s flag for greeting trains."),
            t("围巾末端脱线。", "Frayed hem."),
        ),
        (
            "D05",
            "",
            t("铜钥匙", "Key"),
            t("开灯室的老钥匙。", "Old brass key to the lantern room."),
            t("挂一根蓝绳。", "Blue cord."),
        ),
    ]


def scenes(t, number):
    def shot(refs, zh, en, line="", translation=""):
        return refs.split(), t(zh, en), t(line, translation)

    if number == 1:
        return [
            (
                t("无人的月台", "Empty platform"),
                t("送走海岸线最后一班车。", "See off the final coastal train."),
                [
                    shot(
                        "S01 S02",
                        "雨停了，远处亮起车灯。",
                        "The rain stops. Headlights appear in the distance.",
                    ),
                    shot(
                        "S01 S03 C01 D01",
                        "许岚沿黄线找到旧票上的车厢号。",
                        "Lan follows the yellow line to the carriage on her ticket.",
                    ),
                    shot(
                        "S01 S02 C02 D03",
                        "站长合上怀表，打开广播。",
                        "The stationmaster closes his watch and switches on the PA.",
                        "末班车，开往白石。",
                        "Last train to White Rock.",
                    ),
                    shot(
                        "S01 S03 C03 C01",
                        "列车员替许岚扶住车门。",
                        "The conductor holds the door for Lan.",
                        "就你一个？",
                        "Just you?",
                    ),
                    shot(
                        "S03 S01 C01",
                        "许岚回头看了一眼空荡荡的月台。",
                        "Lan glances back at the empty platform.",
                        "还有人等我。",
                        "Someone’s waiting at the other end.",
                    ),
                    shot(
                        "S02 S01 C02",
                        "站长挥帽，站牌滑出画面。",
                        "The stationmaster waves his cap as the sign slips away.",
                    ),
                ],
            ),
            (
                t("沿海弯道", "Coastal bend"),
                t(
                    "列车转过海岬，许岚第一次看见那道熟悉的灯光。",
                    "Lan catches a familiar glint as the train rounds the headland.",
                ),
                [
                    shot(
                        "S02 S06",
                        "列车贴着海崖转弯，露出渔港。",
                        "The train curves along the cliff, revealing the harbor.",
                    ),
                    shot(
                        "S02 S05",
                        "海雾深处一点白光忽明忽暗。",
                        "A white light flickers in the sea mist.",
                    ),
                    shot(
                        "S02 S03 S05 C01",
                        "许岚转向车窗，灯塔的光扫过她的侧脸。",
                        "Lan turns to the window as the lighthouse beam sweeps across her face.",
                        "原来你还在。",
                        "You’re still here.",
                    ),
                    shot(
                        "S05 S02",
                        "光束横过海面，追上列车。",
                        "The beam crosses the water and catches the train.",
                    ),
                    shot(
                        "S02 S03 C01",
                        "许岚用袖口擦去玻璃上的雾气。",
                        "Lan wipes the mist from the glass with her sleeve.",
                    ),
                    shot(
                        "S03 S02 C03",
                        "列车员俯身望向窗外。",
                        "The conductor leans toward the glass.",
                        "那塔都灭了十年了。",
                        "That light went out ten years ago.",
                    ),
                ],
            ),
            (
                t("旧车票", "Old ticket"),
                t("从旧票背面找到一串暗号。", "Find the code on the ticket."),
                [
                    shot(
                        "S03 S02 C01 D01",
                        "许岚摊平褪色的车票。",
                        "Lan smooths out the faded ticket.",
                    ),
                    shot(
                        "S03 S01 C01 D01",
                        "她对着窗光辨认起点站。",
                        "She holds it to the light to read the origin.",
                        "南湾，十年前的今天。",
                        "South Bay. Ten years ago today.",
                    ),
                    shot(
                        "S03 S02 C03 D01",
                        "票钳停在旧缺口边。",
                        "The punch pauses by the old notch.",
                        "翻过来瞧瞧。",
                        "Turn it over.",
                    ),
                    shot(
                        "S03 S05 C01 D01",
                        "她沿着票背的长线和圆点比画。",
                        "Lan traces a dash and dots on the back.",
                    ),
                    shot(
                        "S03 S05 C01 D01",
                        "她轻敲玻璃，重复那个节奏。",
                        "She taps the rhythm on the glass.",
                        "一长，两短。",
                        "One long, two short.",
                    ),
                    shot(
                        "S03 S04 C03 D01",
                        "列车员点头，洞口吞没夕阳。",
                        "The conductor nods as the tunnel swallows the sun.",
                        "你爸的接站信号。",
                        "Your father’s welcome signal.",
                    ),
                ],
            ),
            (
                t("隧道里的回声", "Tunnel echoes"),
                t("用汽笛回应灯号。", "Answer the light with the whistle."),
                [
                    shot(
                        "S04 S03",
                        "车厢灯在暗处晃了晃。",
                        "The carriage lights flicker in the dark.",
                    ),
                    shot(
                        "S04 S02",
                        "铁轨声沿洞壁传回来。",
                        "The clatter of wheels echoes off the tunnel walls.",
                    ),
                    shot(
                        "S03 S04 C01 C03",
                        "许岚抓住列车员的袖口。",
                        "Lan takes the conductor’s sleeve.",
                        "能替我回一声吗？",
                        "Could you answer for me?",
                    ),
                    shot(
                        "S04 S03 C03",
                        "列车员按下对讲键，一声长笛响起。",
                        "The conductor radios ahead. One long whistle sounds.",
                    ),
                    shot(
                        "S03 S04 C01",
                        "两声短笛后，她闭上眼。",
                        "Two short whistles follow. Lan closes her eyes.",
                    ),
                    shot(
                        "S04 S05",
                        "光点在隧道出口放大。",
                        "A speck of light expands at the tunnel mouth.",
                    ),
                ],
            ),
            (
                t("海雾散去", "Fog lifts"),
                t("看清塔上有人在等。", "Reveal someone waiting at the tower."),
                [
                    shot(
                        "S05 S06",
                        "雾散了，白塔立在礁石上。",
                        "Fog lifts to reveal the tower on the rocks.",
                    ),
                    shot(
                        "S03 S05 C01",
                        "许岚贴近玻璃，屏住呼吸。",
                        "Lan leans into the glass and holds her breath.",
                    ),
                    shot(
                        "S05 S06 C05 D04",
                        "塔顶有人举起一条红围巾。",
                        "A figure raises a red scarf atop the tower.",
                    ),
                    shot(
                        "S03 S05 C01 D04",
                        "她认出那道脱线的边。",
                        "She recognizes the frayed hem.",
                        "是我织的那条。",
                        "I knitted that.",
                    ),
                    shot(
                        "S05 S02 C05 D04",
                        "守塔人朝列车挥了三下。",
                        "The keeper waves at the train three times.",
                    ),
                    shot(
                        "S02 S06",
                        "车轮放缓，海鸟从港口飞起。",
                        "Wheels slow as gulls rise from the harbor.",
                    ),
                ],
            ),
            (
                t("终点站", "Last stop"),
                t(
                    "把悬念留给码头上的邮差。",
                    "Leave the mystery with the postman on the pier.",
                ),
                [
                    shot(
                        "S06 S02",
                        "列车停在渔港边。",
                        "The train stops beside the harbor.",
                    ),
                    shot(
                        "S06 S03 C01",
                        "许岚跳下车，回身道谢。",
                        "Lan steps down and turns back.",
                        "谢谢你的汽笛。",
                        "Thanks for the whistle.",
                    ),
                    shot(
                        "S02 S06 C03",
                        "列车员隔着车窗指向栈桥。",
                        "The conductor points to the pier through the window.",
                    ),
                    shot(
                        "S06 S05 C04 D02",
                        "邮差从包里取出泛黄的信封。",
                        "A postman takes a yellow envelope from his bag.",
                        "许岚？",
                        "Lan Xu?",
                    ),
                    shot(
                        "S06 S02 C01 C04",
                        "她停下脚步，列车在身后熄灯。",
                        "Lan stops as the train lights go out behind her.",
                        "您认识我？",
                        "Do I know you?",
                    ),
                    shot(
                        "S06 S05 C04 D02",
                        "邮差把信举到灯光里。",
                        "He holds the letter to the light.",
                        "你爸让我等这趟车。",
                        "Your dad told me to wait for this train.",
                    ),
                ],
            ),
        ]

    return [
        (
            t("栈桥尽头", "End of the pier"),
            t("两位老友按约定碰面。", "Bring two old friends together."),
            [
                shot(
                    "S06 S02",
                    "渔船在最后一节车厢的倒影里摇晃。",
                    "A boat rocks in the reflection of the last carriage.",
                ),
                shot(
                    "S06 S05 C05",
                    "守塔人提灯沿石阶走下。",
                    "The keeper descends the steps with a lantern.",
                ),
                shot(
                    "S05 S06 C05 D05",
                    "一串铜钥匙在他腰间响。",
                    "Brass keys jingle at his belt.",
                ),
                shot(
                    "S06 S05 C04 C05",
                    "邮差顶着海风喊住老友。",
                    "The postman calls out over the wind.",
                    "人接到了！",
                    "She’s here!",
                ),
                shot(
                    "S05 S06 C05 D04",
                    "守塔人解下围巾，递给许岚。",
                    "The keeper unties the scarf and hands it to Lan.",
                ),
                shot(
                    "S06 S05 C01 C05 D04",
                    "许岚把围巾贴在脸上。",
                    "Lan holds the scarf to her cheek.",
                    "灯是您开的？",
                    "Did you turn it on?",
                ),
            ],
        ),
        (
            t("迟到的信", "Late delivery"),
            t("信上写明交付日期。", "Reveal the delivery instructions."),
            [
                shot(
                    "S05 S06 C05",
                    "灯束越过守塔人的肩膀。",
                    "The beam passes over the keeper’s shoulder.",
                    "替你爸值最后一班。",
                    "Covering your dad’s last shift.",
                ),
                shot(
                    "S06 S05 C04 C01 D02",
                    "跟着两人穿过栈桥，信换了手。",
                    "Follow the pair along the pier as the letter changes hands.",
                ),
                shot(
                    "S06 S03 C01 D01 D02",
                    "许岚把信封邮戳和旧票并在一起。",
                    "Lan compares the postmark with her ticket.",
                    "同一天。",
                    "The same day.",
                ),
                shot(
                    "S06 S02 C04 D02",
                    "邮差指向信封下方的小字。",
                    "The postman points to the fine print.",
                    "等海岸线末班车。",
                    "Wait for the last coastal train.",
                ),
                shot(
                    "S02 S06 C01 D02",
                    "许岚沿折痕拆开信封。",
                    "Lan opens the envelope along the crease.",
                ),
                shot(
                    "S06 S05 C01 D02",
                    "她看向第一行，又抬头看塔。",
                    "She reads the first line, then looks up.",
                    "岚岚，帮我关盏灯。",
                    "Lan, turn out a light for me.",
                ),
            ],
        ),
        (
            t("登塔", "The climb"),
            t("接过父亲的最后一次值班。", "Let Lan take over the final watch."),
            [
                shot(
                    "S06 S05 C01 C05",
                    "许岚追上守塔人，踏上礁石。",
                    "Lan catches up with the keeper on the rocks.",
                ),
                shot(
                    "S05 S06 C05 D05",
                    "守塔人把蓝绳套上她的手腕。",
                    "He slips the blue cord over her wrist.",
                    "往左拧。",
                    "Turn it left.",
                ),
                shot(
                    "S05 S06 C01 D05",
                    "铜钥匙在锁孔里转了半圈。",
                    "Lan turns the key halfway in the lock.",
                ),
                shot(
                    "S05 S06 C01 D04",
                    "红围巾扫过狭窄的旋梯。",
                    "The red scarf brushes the spiral stairs.",
                ),
                shot(
                    "S05 S06 C01",
                    "她推开灯室的门。",
                    "She pushes open the lantern room door.",
                ),
                shot(
                    "S05 S02 C01",
                    "从塔顶望去，列车只剩一条细线。",
                    "From the tower the train is a thin line.",
                    "原来这么远啊。",
                    "So far away.",
                ),
            ],
        ),
        (
            t("信的背面", "The other side"),
            t("揭开父亲每晚开灯的缘由。", "Discover why her father kept the light on."),
            [
                shot(
                    "S05 S06 C01 D02",
                    "风翻过信纸，背面还有字。",
                    "The wind flips the letter. More words on the back.",
                ),
                shot(
                    "S05 S02 C01 D02",
                    "许岚靠着灯架轻声读。",
                    "Lan leans against the lamp and reads aloud.",
                    "你走那天，我没去送。",
                    "I missed your train that day.",
                ),
                shot(
                    "S02 S03 C01 D02",
                    "十年前的车窗映出她低垂的脸。",
                    "Ten years earlier, Lan’s downcast face reflects in the glass.",
                    "怕你看我一眼。",
                    "I was afraid you’d see me.",
                ),
                shot(
                    "S03 S05 C01 D02",
                    "那时的她错过了窗外的灯号。",
                    "She misses the light passing her window.",
                    "又舍不得走。",
                    "And change your mind.",
                ),
                shot(
                    "S05 S06 C01 D02",
                    "回到塔顶，许岚把信翻到末行。",
                    "Back in the tower, Lan reaches the last line.",
                    "这回，换我等你。",
                    "This time I’ll wait for you.",
                ),
                shot(
                    "S05 S02 C01 D01 D02",
                    "她把旧车票夹进信里。",
                    "She folds the ticket into the letter.",
                ),
            ],
        ),
        (
            t("收灯", "Lights out"),
            t("让最后的灯号落在归人手中。", "Give Lan the final signal."),
            [
                shot(
                    "S05 S06 C01",
                    "许岚把手放上灯闸。",
                    "Lan rests her hand on the switch.",
                ),
                shot(
                    "S05 S02 C01",
                    "她让灯光在车头停了三秒。",
                    "She holds the beam on the engine for three seconds.",
                ),
                shot(
                    "S05 S06 C01",
                    "她拨了两下开关。",
                    "She flicks the switch twice.",
                    "爸，我到家了。",
                    "Dad, I’m home.",
                ),
                shot(
                    "S02 S05 C03",
                    "列车员闪了两下手电。",
                    "The conductor flashes a torch twice.",
                ),
                shot(
                    "S05 S06 C01 D05",
                    "许岚拉下灯闸，锁好门。",
                    "Lan cuts the power and locks the door.",
                ),
                shot(
                    "S06 S05 C01 C05 D04",
                    "红围巾沿石阶下行，港口亮起万家灯火。",
                    "The red scarf descends the steps as a thousand windows light the harbor.",
                ),
            ],
        ),
    ]


def assignments(t):
    # Episode (0 = whole project), shot, stage, title, status, days until due.
    return [
        (
            1,
            "D04",
            "声音",
            t("补录隧道里的汽笛回声", "Record the whistle echo"),
            "待开始",
            3,
        ),
        (1, None, "剪辑", t("剪出 30 秒预告片", "Cut a 30-second teaser"), "待开始", 5),
        (
            1,
            "F02",
            "分镜",
            t("补画终点站下车镜头", "Storyboard the final stop"),
            "进行中",
            2,
        ),
        (
            1,
            "A03",
            "声音",
            t("混录月台雨声和广播", "Mix rain and station PA"),
            "待验收",
            1,
        ),
        (
            1,
            "C01",
            "资产",
            t("确认旧车票的票面细节", "Approve the ticket design"),
            "已完成",
            -5,
        ),
        (
            1,
            "B01",
            "视频",
            t("合成列车过弯远景", "Composite the wide shot"),
            "已完成",
            -3,
        ),
        (2, "A01", "分镜", t("绘制渔港全景", "Board the harbor vista"), "已完成", -6),
        (
            2,
            "A03",
            "资产",
            t("制作守塔人的钥匙串", "Design the keeper’s keys"),
            "已完成",
            -7,
        ),
        (
            2,
            "A04",
            "声音",
            t("采集码头环境声", "Record the harbor ambience"),
            "已完成",
            -8,
        ),
        (2, "B01", "视频", t("合成塔顶探照灯", "Composite the beacon"), "已完成", -9),
        (
            2,
            "B02",
            "分镜",
            t("拆解码头长镜头", "Plan the long pier take"),
            "已完成",
            -10,
        ),
        (2, "B03", "资产", t("绘制旧信封上的邮戳", "Draw the postmark"), "已完成", -11),
        (
            0,
            None,
            "策划",
            t("确定两集结构", "Lock the two-episode outline"),
            "已完成",
            -12,
        ),
        (
            0,
            None,
            "剧本",
            t("定稿许岚的独白", "Finalize Lan’s monologue"),
            "已完成",
            -13,
        ),
        (
            0,
            None,
            "资产",
            t("整理沿海铁路参考图", "Collect rail references"),
            "已完成",
            -14,
        ),
        (
            0,
            None,
            "声音",
            t("录制列车轮轨声", "Record the wheels on the track"),
            "已完成",
            -15,
        ),
        (0, None, "视频", t("确定黄昏色调", "Set the dusk palette"), "已完成", -16),
        (0, None, "剪辑", t("剪辑片头序列", "Cut the title sequence"), "已完成", -17),
        (0, None, "资产", t("定稿角色服装", "Lock the costumes"), "已完成", -18),
        (0, None, "声音", t("录制片头音乐", "Record the opening theme"), "已完成", -19),
        (0, None, "审核", t("核对道具连续性", "Check prop continuity"), "已完成", -20),
    ]
