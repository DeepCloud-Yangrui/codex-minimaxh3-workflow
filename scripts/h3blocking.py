"""Original geometric blocking exercises. These are not images to send to a model."""


def exercise(number):
    n = {6:96, 7:96, 9:96, 11:72, 12:48}[number]
    cam = dict(width=768, height=448, fps=24, keys=[[0,384,224,1]])
    stage = {}
    phases = []
    action = dict(shot_id=f"S{number:03d}", frames=n, subject="receiver", goal="support",
                  phases=phases, prop="box", min_visible=6)
    def phase(name, start, end, regions, minimum=6):
        phases.append(dict(id=name, start=start, end=end, regions=regions.split(), min_frames=minimum))

    def node(name, shape, z, *keys, **kw):
        stage[name] = dict(shape=shape, z=z, keys=[list(k) for k in keys], **kw)

    def grasp(start,end,x,y):
        return [dict(start=start, end=end, parent="box", offset=[x,y,0])]

    if number == 6:
        phase("offer",0,24,"giver box")
        phase("reach",24,48,"hand box")
        phase("hold",48,66,"giver hand box")
        phase("release",66,84,"giver hand box")
        phase("settle",84,96,"hand box")
        node("box","parcel",6,[0,256,231,0],[44,376,219,0],[65,396,219,0],[95,485,240,0])
        node("left","shoulder",1,[0,108,174,35],[65,129,174,29],[95,102,174,18],tone="blue")
        node("seller","head",2,[0,0,-74,31],parent="left")
        node("shoulder","shoulder",1,[0,670,169,-32],[48,645,172,-40],[95,664,172,-29])
        node("head","head",2,[0,0,-75,-39],parent="shoulder")
        node("giver","hand",8,[0,207,259,0],[66,341,253,0],[95,197,284,0],attach=grasp(0,66,-55,34),arm="left")
        node("hand","hand",8,[0,580,274,0],[47,414,259,0],attach=grasp(48,96,37,40),arm="shoulder")
    elif number == 7:
        action.update(goal="turn", turn_by=42)
        phase("prepare",0,16,"head shoulder")
        phase("turn",16,60,"head shoulder")
        phase("finish",60,72,"head shoulder",8)
        phase("push",72,96,"box")
        cam["keys"] += [[72,384,224,1],[95,422,243,1.20]]
        node("shoulder","shoulder",1,[0,448,167,-36],[19,448,167,-36],[59,362,167,44])
        node("head","head",2,[0,0,-75,-37],[15,0,-75,-37],[51,0,-75,47],parent="shoulder")
        node("box","parcel",6,[0,339,265,0],[17,339,265,0],[39,388,258,0],[59,471,261,0])
        node("hand","hand",8,[0,0,0,0],attach=grasp(0,96,37,40),arm="shoulder")
        node("other","hand",8,[0,0,0,0],attach=grasp(0,96,-52,34),arm="shoulder")
    elif number == 9:
        action.update(table=338, prop_radius=40, goal="place")
        phase("above",0,24,"box hand")
        phase("approach",24,48,"box hand")
        phase("supported",48,64,"box hand")
        phase("release",64,84,"box hand")
        phase("settle",84,96,"box",8)
        node("surface","table",0,[0,395,338,0])
        node("shoulder","shoulder",1,[0,190,150,34],[49,232,200,46],[95,201,163,31])
        node("head","head",2,[0,0,-74,35],[48,13,-69,39],parent="shoulder")
        node("box","parcel",6,[0,378,200,0],[23,404,221,0],[48,440,298,0])
        node("hand","hand",8,[0,0,0,0],[64,381,331,0],[83,293,279,0],attach=grasp(0,64,-57,34),arm="shoulder")
        node("other","hand",7,[0,0,0,0],[64,505,315,0],[83,338,226,0],attach=grasp(0,64,62,18),arm="shoulder")
    elif number == 11:
        action.update(goal="nod")
        phase("ready",0,16,"head")
        phase("dip",16,36,"head")
        phase("return",36,56,"head")
        phase("settle",56,72,"head",8)
        node("shoulder","shoulder",1,[0,384,205,10])
        node("head","head",2,[0,0,-75,9],[16,0,-75,9],[35,5,-57,8],[55,0,-75,9],parent="shoulder")
    else:
        action.update(goal="still",still_reason="The seal remains flat after the hand leaves.")
        phase("hold",0,n,"box")
        node("surface","table",0,[0,395,338,0])
        node("box","parcel",6,[0,440,298,0])
    return dict(action=action,tracks=stage,camera=cam,cut=[0,n])
