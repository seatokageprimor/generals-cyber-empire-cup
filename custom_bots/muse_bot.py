from collections import deque
import random

DIRS=[(-1,0,'U'),(1,0,'D'),(0,-1,'L'),(0,1,'R')]

class Bot:
    def __init__(self, player_id, seed):
        self.me=player_id; self.enemy=1-player_id; self.seed=seed
        self.rng=random.Random(seed*10007+player_id)
        self.enemy_general=None
        self.known_cities=set()

    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    def _move(self, obs):
        H=obs["height"]; W=obs["width"]
        terrain=obs["terrain"]; owner=obs["owner"]; army=obs["army"]
        step=obs.get("step",0)
        if obs.get("enemy_general"):
            self.enemy_general=tuple(obs["enemy_general"])
        my_gen=tuple(obs["my_general"]) if obs.get("my_general") else None
        # remember cities seen
        for r in range(H):
            for c in range(W):
                if terrain[r][c] in (2,3):
                    self.known_cities.add((r,c))
        mine=[(r,c) for r in range(H) for c in range(W) if owner[r][c]==self.me and army[r][c]>=2]
        if not mine:
            return None
        total_army=sum(army[r][c] for r in range(H) for c in range(W) if owner[r][c]==self.me)
        land=sum(1 for r in range(H) for c in range(W) if owner[r][c]==self.me)

        # BFS distance field from target set over passable (not mountain; fog passable)
        def dist_field(targets):
            dist=[[-1]*W for _ in range(H)]; q=deque()
            for (r,c) in targets:
                if 0<=r<H and 0<=c<W and dist[r][c]<0:
                    dist[r][c]=0; q.append((r,c))
            while q:
                r,c=q.popleft()
                for dr,dc,_ in DIRS:
                    nr,nc=r+dr,c+dc
                    if 0<=nr<H and 0<=nc<W and dist[nr][nc]<0 and terrain[nr][nc]!=1:
                        dist[nr][nc]=dist[r][c]+1; q.append((nr,nc))
            return dist

        # targets: enemy general > frontier (non-mine adjacent reachable) > fog
        frontier=[]
        for r in range(H):
            for c in range(W):
                if owner[r][c]!=self.me and terrain[r][c]!=1:
                    # adjacent to mine?
                    for dr,dc,_ in DIRS:
                        nr,nc=r+dr,c+dc
                        if 0<=nr<H and 0<=nc<W and owner[nr][nc]==self.me:
                            frontier.append((r,c)); break
        fog=[(r,c) for r in range(H) for c in range(W) if terrain[r][c] in (-1,-2)]
        d_front=dist_field(frontier) if frontier else None
        d_fog=dist_field(fog) if fog else None
        d_egen=dist_field([self.enemy_general]) if self.enemy_general else None
        d_mygen=dist_field([my_gen]) if my_gen else None

        # enemy threat near my general?
        threat=0
        if my_gen:
            for r in range(H):
                for c in range(W):
                    if owner[r][c]==self.enemy and d_mygen and 0<=d_mygen[r][c]<=6:
                        threat=max(threat, army[r][c]-(d_mygen[r][c]*2))

        biggest=max((army[r][c] for r,c in mine),default=0)
        best=None; best_score=-1e18
        for (r,c) in mine:
            a=army[r][c]
            is_gen = my_gen==(r,c)
            for dr,dc,ch in DIRS:
                nr,nc=r+dr,c+dc
                if not (0<=nr<H and 0<=nc<W): continue
                t=terrain[nr][nc]
                if t==1: continue
                o=owner[nr][nc]; na=army[nr][nc]
                # decide half vs all: half when reinforcing own land with big stack far from front, or leaving general guard
                send_all=a-1; send_half=a//2
                for half in (False,True):
                    send=send_half if half else send_all
                    if send<1: continue
                    score=self.rng.random()*0.5
                    capture = send>na
                    if o==self.me:
                        # reinforcement move: value by getting closer to frontier/enemy
                        if d_front and d_front[r][c]>=0 and d_front[nr][nc]>=0:
                            score += (d_front[r][c]-d_front[nr][nc])* (3.0+ min(send,80)*0.15)
                        if d_egen and d_egen[r][c]>=0 and d_egen[nr][nc]>=0:
                            score += (d_egen[r][c]-d_egen[nr][nc])*(6.0+min(send,80)*0.25)
                        if d_fog and d_fog[r][c]>=0 and d_fog[nr][nc]>=0 and step<300:
                            score += (d_fog[r][c]-d_fog[nr][nc])*0.8
                        # don't drain general / cities unless big or threat low
                        if is_gen:
                            score -= 30 if not half else 8
                            if threat>0: score-=200
                        if terrain[r][c]==2 and not half and a<40:
                            score-=10
                        # avoid shuffling small stacks back and forth: only move if improving distance
                        if d_front and d_front[nr][nc]>=d_front[r][c] and not (d_egen and d_egen[nr][nc]<d_egen[r][c]):
                            score-=5
                        # prefer half for pure transport to keep source
                        if half: score+=1
                        # gather toward biggest frontier stack late game handled by distance
                    else:
                        # attack / expand
                        if t==3 and o==self.enemy:
                            score += 100000 if capture else (600+send*3 if send>=8 else -500)
                        elif t==2:
                            # city: neutral cities usually ~40-50
                            if capture:
                                score += 700 + (300 if o==self.enemy else 0)
                            else:
                                # only chip if big stack and early city rush worthwhile
                                score += -20 if send<25 else 5
                                if o==-1 and na>send and step<150:
                                    score-=100  # don't waste early on city
                        elif o==self.enemy:
                            if capture:
                                score += 260 + na*0.8
                            else:
                                score += -160  # never chip ordinary enemy land
                        elif o==-1:
                            if t in (-1,-2):
                                # fog explore
                                score += 150 + (60 if step<200 else 0)
                                if send>20 and half: score+=5
                            else:
                                if capture:
                                    score += 110 + (10 if na==0 else 0)
                                    # expansion efficiency: prefer cheap captures early
                                    if step<200: score += max(0, 20-na*2)
                                else:
                                    score -= 160
                        if half:
                            # half usually worse for capture, better to leave guard
                            score -= 15 if capture else 0
                            if is_gen: score+=20
                        if is_gen and not half:
                            score -= 25
                            if threat>0: score-=200
                    if a>=biggest*0.9 and a>=20:
                        if d_egen and d_egen[nr][nc]>=0 and d_egen[r][c]>=0:
                            score += (d_egen[r][c]-d_egen[nr][nc])*40
                        elif d_front and d_front[nr][nc]>=0 and d_front[r][c]>=0:
                            score += (d_front[r][c]-d_front[nr][nc])*15
                    # late game: push enemy general
                    if d_egen and o!=self.me and step>600 and capture:
                        score += max(0, 30-d_egen[nr][nc])*2 if d_egen[nr][nc]>=0 else 0
                    if score>best_score:
                        best_score=score
                        best=(r,c,ch,True) if half else (r,c,ch)
        # if best is terrible, wait to accumulate (but expand early)
        if best is None or best_score< -20:
            return None
        return best
