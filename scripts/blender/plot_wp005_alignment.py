"""Plot M-002's delivered alignment and measured clearance from JSON."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("path","anchors","geometry","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    options=parser.parse_args()
    route=read(options.path)
    anchors=read(options.anchors)
    qa=read(options.geometry)
    points=route["points"]
    xyz=[row["blender"]["position"] for row in points]
    x,y,z=zip(*xyz)
    s=[row["arc_length_m"] for row in points]
    grade=[row["descent_angle_deg"] for row in points]
    curvature=[row["curvature_3d_m_inv"] for row in points]
    signed=[row["signed_plan_curvature_m_inv"] for row in points]
    min_clear=qa["lowest_sampled_headroom"]

    fig,(plan,profiles)=plt.subplots(1,2,figsize=(14.4,8.4),width_ratios=(1.14,1),
                                      constrained_layout=True,gridspec_kw={"wspace":0.12})
    profiles.remove()
    metrics=profiles.get_subplotspec().subgridspec(3,1,hspace=.08)
    elevation,slope,bend=[fig.add_subplot(metrics[i]) for i in range(3)]
    fig.patch.set_facecolor("#f5f7f9")
    fig.suptitle(f"M-002  |  Swept alignment {route['version']}  ·  {s[-1]:.2f} m 3D length",fontsize=19,
                 color="#18313d",fontweight="bold")

    def rectangle(axes,coords,color,label):
        x0,x1,y0,y1=coords
        axes.add_patch(Rectangle((x0,y0),x1-x0,y1-y0,facecolor=color,edgecolor="#566e76",
                                 linewidth=0.6,alpha=0.46,label=label))

    rectangle(plan,(0,12,-14,0),"#8c9fb3","M-001 tower envelope")
    regions=anchors["landing_QA"]
    rectangle(plan,regions["independent_footprint_local_xy_m"],"#57bbdf","Independent landing area")
    rectangle(plan,regions["reserve_west_shore_local_xy_m"],"#9ab781","West-bank return reserve")
    segments=list(zip(zip(x,y),zip(x[1:],y[1:])))
    track=LineCollection(segments,array=z[:-1],cmap="plasma",linewidths=3.0,zorder=4)
    plan.add_collection(track)
    target=anchors["anchors"]["landing_target"]["blender_local_m"]
    plan.annotate("",xy=target[:2],xytext=xyz[-1][:2],
                  arrowprops={"arrowstyle":"->","linestyle":"--","color":"#214552","lw":1.5})
    plan.scatter(*target[:2],color="#214552",marker="x",s=40,zorder=6)
    plan.scatter(x[0],y[0],color="#18313d",s=30,zorder=5)
    plan.set(xlim=(-0.9,39.2),ylim=(-20.1,1),aspect="equal",xlabel="Blender X / east (m)",
             ylabel="Blender Y / north (m)",title="Plan and outlet reservation")
    plan.legend(loc="lower left",frameon=False,fontsize=8)
    fig.colorbar(track,ax=plan,label="Channel floor Z (m)",shrink=.43,orientation="horizontal",pad=.04)

    for ax in (plan,elevation,slope,bend):
        ax.grid(True,alpha=.22,color="#455b65",linewidth=.6)
        ax.set_axisbelow(True)
        for name in ("top","right"):
            ax.spines[name].set_visible(False)
    phases=route["segments"]
    end=phases[3]["arc_start_m"]
    begin=phases[2]["arc_start_m"]
    for ax in (elevation,slope,bend):
        ax.set_xlim(0,s[-1])
        ax.axvspan(begin,end,alpha=.12,color="#5cb9c6",label="Constant-radius helix")
        ax.axvline(min_clear["path_s_m"],color="#b87238",ls="--",lw=1)
    elevation.plot(s,z,color="#0a6176",lw=2)
    elevation.set(ylabel="Floor Z (m)",title="Elevation, slope and curvature along arc length")
    elevation.text(.99,.91,f"Min. sampled clearance: {min_clear['clearance_m']:.2f} m",
                   transform=elevation.transAxes,ha="right",va="top",fontsize=8,color="#7a431c")
    slope.plot(s,grade,color="#d1763c",lw=2)
    slope.set(ylabel="Descent (°)",ylim=(-.15,10.15))
    bend.plot(s,curvature,color="#7c578d",lw=1.8,label="3D curvature")
    bend.plot(s,signed,color="#347991",lw=1.4,ls="--",label="Signed plan curvature")
    bend.set(ylabel="Curvature (1/m)",xlabel="Arc length (m)")
    bend.legend(loc="lower left",fontsize=8,frameon=False)
    for ax in (elevation,slope):
        ax.tick_params(labelbottom=False)

    if options.output.exists():
        raise FileExistsError(options.output)
    fig.savefig(options.output,dpi=145)


if __name__=="__main__":
    main()
