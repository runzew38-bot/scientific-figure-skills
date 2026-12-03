"""Projection from Cartesian angstrom to node-local mm. Camera points from cell centre towards viewer."""
import itertools
import math

from crystal_structure import cartesian, cross, dot, scalar, unit, vector

CORNERS = tuple(itertools.product((0,1),repeat=3))
EDGES = tuple((a,b) for a,b in itertools.combinations(CORNERS,2) if sum(x!=y for x,y in zip(a,b))==1)


class Camera:
    def __init__(self,rows,view,origin):
        self.rows = rows
        self.center = cartesian((.5,.5,.5),rows)
        self.front = unit(view["camera"])
        self.right = unit(cross(view["up"],self.front))
        self.up = cross(self.front,self.right)
        self.origin = origin
        self.scale = scalar(view["mm_per_angstrom"])
        self.eye = None
        if self.scale<=0:
            raise ValueError("Projection scale must be positive")
        if view["projection"]=="perspective":
            self.eye = scalar(view["eye_distance"])
            if self.eye<=max(self.depth(c) for c in CORNERS):
                raise ValueError("Perspective camera must be in front of the entire cell")
        elif view["projection"]!="orthographic":
            raise ValueError("Unknown projection")

    def relative(self,f):
        return tuple(a-b for a,b in zip(cartesian(f,self.rows),self.center))

    def depth(self,f):
        return dot(self.relative(f),self.front)

    def factor(self,f):
        return self.scale if self.eye is None else self.scale*self.eye/(self.eye-self.depth(f))

    def project(self,f):
        v = self.relative(f)
        k = self.factor(f)
        return (self.origin[0]+k*dot(v,self.right), self.origin[1]-k*dot(v,self.up))


def indices(values):
    if len(vector(values))!=3 or any(type(i)!=int for i in values) or not any(values):
        raise ValueError("Use a nonzero three-index integer tuple in the declared direct basis")
    return values


def plane_section(hkl,offset):
    """Convex section h*u+k*v+l*w=offset in the closed fractional cell."""
    hkl = indices(hkl)
    offset = scalar(offset)
    points = []
    for a,b in EDGES:
        da,db = dot(a,hkl)-offset,dot(b,hkl)-offset
        candidates = [p for p,d in ((a,da),(b,db)) if abs(d)<1e-10]
        if da*db<0:
            candidates.append(tuple(x+(y-x)*da/(da-db) for x,y in zip(a,b)))
        for p in candidates:
            if not any(math.dist(p,q)<1e-9 for q in points):
                points.append(p)
    if len(points)<3:
        raise ValueError("Specified plane has no finite-area section inside the cell")
    center = [sum(col)/len(points) for col in zip(*points)]
    u = unit([x-y for x,y in zip(points[0],center)])
    v = unit(cross(hkl,u))
    def angle(p):
        delta = [x-y for x,y in zip(p,center)]
        return math.atan2(dot(delta,v),dot(delta,u))
    return sorted(points,key=angle)


def periodic_images(site):
    """Display boundary images of one periodic site; keep source id and integer translation."""
    f = site["fractional_coordinates"]
    base = [round(x) if abs(x-round(x))<1e-9 else x for x in f]
    for offsets in itertools.product(*[(0,1) if x==int(x) else (0,) for x in base]):
        shift = tuple(o-math.floor(x) for x,o in zip(base,offsets))
        yield tuple(x+t for x,t in zip(base,shift)),shift
