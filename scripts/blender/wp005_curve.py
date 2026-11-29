"""Continuous plan curvature and vertical grade for M-002, independent of Blender."""

from bisect import bisect_right
from math import atan, ceil, cos, degrees, hypot, pi, sin, sqrt, tau


def smooth(t):
    return t*t*(3-2*t)


def integral_smooth(t):
    return t**3-0.5*t**4


def recovery(t):
    return t**3*(10+t*(-15+6*t))


class Alignment:
    def __init__(self, spec, anchor, turns):
        self.spec = spec
        self.origin = tuple(anchor["blender_local_m"])
        self.turns = turns
        r = self.radius = spec["radius_m"]
        self.lengths = (
            spec["entrance_straight_m"], spec["curvature_ramp_in_m"], tau*r*turns,
            spec["curvature_ramp_out_m"], spec["exit_diagonal_m"], spec["east_recovery_m"], spec["runout_m"],
        )
        self.ends = tuple(sum(self.lengths[:i]) for i in range(8))
        self.names = ("entry_straight", "entry_blend", "helix", "unwind",
                      "outbend_diagonal", "outbend_recovery", "exit_runout")
        self.helix_start, self.helix_end = self.ends[2:4]
        self.ramp_stop = self.ends[4]
        self.flat = spec["level_entrance_m"]
        self.end_grade = spec["end_grade"]
        self.gain = (self.helix_start-self.flat)/2 + self.helix_end-self.helix_start + self.lengths[3]/2
        self.helix_grade = (self.origin[2]-spec["exit_bottom_z_m"]
                            -self.end_grade*(self.lengths[3]/2+self.ends[-1]-self.ramp_stop))/self.gain
        self.headings = [0.0]
        a, b, c, d, e, f, g = self.lengths
        for change in (0, -b/(2*r), -c/r, -d/(2*r), 0):
            self.headings.append(self.headings[-1]+change)
        self.goal_heading = -tau*round(turns)
        self.headings.extend((self.goal_heading,self.goal_heading))
        self.table = self.integrate()
        self.horizontal = [row[0] for row in self.table]
        self.arc = [row[3] for row in self.table]

    @property
    def total(self):
        return self.arc[-1]

    def plan(self, h):
        i = min(6,bisect_right(self.ends,h)-1)
        length = self.lengths[i]
        t = min(1,max(0,(h-self.ends[i])/length))
        yaw = self.headings[i]
        r = self.radius
        if i == 1:
            return yaw-length*integral_smooth(t)/r,-smooth(t)/r
        if i == 2:
            return yaw-length*t/r,-1/r
        if i == 3:
            return yaw-length*(t-integral_smooth(t))/r,-(1-smooth(t))/r
        if i == 5:
            change = self.goal_heading-yaw
            return yaw+change*recovery(t),change*30*t*t*(1-t)**2/length
        return yaw,0.0

    def elevation(self, h):
        start_z = self.origin[2]
        g = self.helix_grade
        end = self.end_grade
        if h <= self.flat:
            return start_z,0,0
        if h <= self.helix_start:
            length = self.helix_start-self.flat
            t = (h-self.flat)/length
            return start_z-g*length*integral_smooth(t),g*smooth(t),g*6*t*(1-t)/length
        drop = g*((self.helix_start-self.flat)/2+min(h,self.helix_end)-self.helix_start)
        if h <= self.helix_end:
            return start_z-drop,g,0
        length = self.ramp_stop-self.helix_end
        t = min(1,(h-self.helix_end)/length)
        drop += length*(g*t+(end-g)*integral_smooth(t))
        if h <= self.ramp_stop:
            return start_z-drop,g+(end-g)*smooth(t),(end-g)*6*t*(1-t)/length
        return start_z-drop-end*(h-self.ramp_stop),end,0

    def integrate(self):
        breaks = sorted({*self.ends,self.flat})
        x,y,z=self.origin
        table=[(0,x,y,0.0)]
        arc=0.0

        def speed(h):
            yaw,_=self.plan(h)
            _,grade,_=self.elevation(h)
            return cos(yaw),sin(yaw),hypot(1,grade)

        for a,b in zip(breaks,breaks[1:]):
            count=ceil((b-a)/self.spec["integration_step_m"])
            step=(b-a)/count
            start=speed(a)
            for i in range(count):
                right=b if i==count-1 else a+(i+1)*step
                center=speed(right-step/2)
                end=speed(right)
                dx,dy,ds=[step*(u+4*v+w)/6 for u,v,w in zip(start,center,end)]
                x+=dx
                y+=dy
                arc+=ds
                table.append((right,x,y,arc))
                start=end
        return table

    @staticmethod
    def interpolate(v, keys, rows):
        idx=max(0,min(len(keys)-2,bisect_right(keys,v)-1))
        a,b=keys[idx:idx+2]
        t=max(0,min(1,(v-a)/(b-a)))
        return tuple(x+(y-x)*t for x,y in zip(rows[idx],rows[idx+1]))

    def h_at_s(self,s):
        return self.interpolate(s,self.arc,self.table)[0]

    def s_at_h(self,h):
        return self.interpolate(h,self.horizontal,self.table)[3]

    def at_h(self,h):
        return self.at_s(self.s_at_h(h))

    def at_s(self,s):
        h,x,y,arc=self.interpolate(s,self.arc,self.table)
        yaw,k=self.plan(h)
        z,g,dg=self.elevation(h)
        ux,uy=cos(yaw),sin(yaw)
        v=hypot(1,g)
        tangent=(ux/v,uy/v,-g/v)
        left=(-uy,ux,0)
        up=(g*ux/v,g*uy/v,1/v)
        curvature=sqrt(k*k/(v**4)+dg*dg/(v**6))
        return {"s":arc,"h":h,"p":(x,y,z),"t":tangent,"l":left,"u":up,
                "grade":g,"curvature":curvature,"plan_curvature":k}

    def stations(self, extra=()):
        positions=[]
        marks=sorted({0.0,self.total,*(self.s_at_h(h) for h in self.ends),*extra})
        for a,b in zip(marks,marks[1:]):
            if b-a < 1e-7:
                continue
            i=max(0,min(6,bisect_right(self.ends,self.h_at_s((a+b)/2))-1))
            step=self.spec["curve_step_m"] if i in (1,2,3,5) else self.spec["straight_step_m"]
            count=ceil((b-a)/step)
            positions.extend(a+(b-a)*j/count for j in range(count))
        positions.append(self.total)
        return [self.at_s(x) for x in positions]

    def summary(self, landing, outer_half_width):
        rows=self.stations()
        first,last=rows[0],rows[-1]
        x,y,z=last["p"]
        x0,x1,y0,y1=landing
        portal_ok=(x0-0.15<=x<=x1-3.0 and y0+outer_half_width<=y<=y1-outer_half_width
                   and last["t"][0]>0.8)
        plan_overlap_tower=sum(1 for row in rows[1:] if row["p"][0]<self.origin[0]-0.005)
        return {
            "spiral_turns":self.turns,"horizontal_radius_m":self.radius,
            "horizontal_length_m":self.ends[-1],"arc_length_m":self.total,
            "drop_m":first["p"][2]-z,"spiral_drop_each_turn_m":tau*self.radius*self.helix_grade,
            "spiral_slope_deg":degrees(atan(self.helix_grade)),
            "exit_slope_deg":degrees(atan(self.end_grade)),
            "max_abs_3d_curvature_m_inv":max(row["curvature"] for row in rows),
            "centerline_samples_west_of_tower_connection_x":plan_overlap_tower,
            "last_position_m":last["p"],"last_tangent":last["t"],"outlet_fits_west_landing_edge":portal_ok,
        }
