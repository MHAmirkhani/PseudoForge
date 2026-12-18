# Native records, as documented by each generator's own input parser. Read the
# entire file before changing it; the caller replaces it only after success.
function die(message) {print eng ": " message > "/dev/stderr"; bad=1; exit 61}
function trim(s) {gsub(/^[ \t]+|[ \t]+$/, "", s); return s}
function num(s) {gsub(/[dD]/,"e",s); return s+0}
function lnum(s) {return s=="s"?0:s=="p"?1:s=="d"?2:s=="f"?3:s+0}
function lname(l) {return substr("spdf",l+1,1)}
function field(r,c, a) {split(X[P[r]],a);return a[c]}
function set(r,c,v, a,n,i,s) {
    if(!(r in P))die("incomplete native record " r)
    n=split(X[P[r]],a); a[c]=v; if(c>n)n=c
    s=a[1];for(i=2;i<=n;i++)s=s " " a[i]; X[P[r]]=s
}
function opt(k) {used[k]=1;return O[k]}
function kw(k,v,equals, i,a,left,n,found) {
    for(i=1;i<=N;i++) {
        if(equals){n=index(X[i],"=");if(!n)continue;left=trim(substr(X[i],1,n-1))}
        else {split(X[i],a);left=a[1]}
        if(tolower(left)==tolower(k)){if(found++)die("duplicate native keyword " k);X[i]=k (equals?" = ":" ") v}
    }
    if(!found)X[++N]=k (equals?" = ":" ") v
}
function uspp_scf( th,to,da) {
    th=num(substr(X[P[3]],1,10)); to=num(substr(X[P[3]],11,10)); da=num(substr(X[P[3]],21,10))
    if("thresh" in O)th=num(opt("thresh"))
    if("tol" in O)to=num(opt("tol"))
    if("damp" in O)da=num(opt("damp"))
    if("damp" in O && da<0.00001)die("SCF damping is below USPP fixed-field precision")
    X[P[3]]=sprintf("%10.3E%10.3E%10.5f",th,to,da) ("maxit" in O?sprintf("%5d",opt("maxit")) substr(X[P[3]],36):substr(X[P[3]],31))
}
BEGIN {
    n=split(opts,a," ");for(i=1;i<=n;i++){j=index(a[i],"=");O[substr(a[i],1,j-1)]=substr(a[i],j+1)}
    n=split(radii,a," ");for(i=1;i<=n;i++){split(a[i],b,":");R[lnum(b[1])]=num(b[2])}
    sf=(scale==""?1:num(scale))
}
{ X[++N]=$0; if($0 !~ /^[ \t]*(#|!|$)/)P[++NRD]=N }
END {
    if(bad)exit 61
    if(eng=="ld1") {
        # The caller applies these two namelist controls to the working copy.
        if("nlcc.new_core" in O)opt("nlcc.new_core")
        if("augmentation.at_rcut" in O)opt("augmentation.at_rcut")
        table=0
        for(r=1;r<=NRD;r++){
            record=tolower(field(r,1))
            if(record=="&inputp")in_inputp=1
            if(in_inputp && record=="/" && field(r+1,1) ~ /^[0-9]+$/){table=r+1;break}
        }
        if(!table || table+num(field(table,1))>NRD)die("missing ld1 generation projector table")
        for(r=table+1;r<=table+num(field(table,1));r++){
            if(field(r,3) !~ /^[0-3]$/ || field(r,4) !~ /^[-+0-9.eEdD]+$/ || num(field(r,4))!=0)continue
            key="projector.shift." lname(num(field(r,3)))
            if(key in O)set(r,5,sprintf("%.10g",num(field(r,5))+num(opt(key))))
        }
    } else if(eng=="oncvpsp" || eng=="oncv-scale") {
        nc=num(field(1,3))+num(field(1,4)); lm=field(nc+2,1)+0
        lr=nc+lm+4; pr=lr+1
        if(nc<1 || lm<0 || lm>3 || NRD<lr+lm+5)die("incomplete ONCVPSP positional input")
        if(eng=="oncv-scale") {
            top=num(field(lr+lm+4,1))
            if(top<=0)die("invalid ONCVPSP output grid rlmax")
            for(l=0;l<=lm;l++) {
                r=nc+3+l;v=num(field(r,2))*sf
                if(v<=0 || v>=top)die("scaled radius reaches ONCVPSP output grid rlmax")
                set(r,2,sprintf("%.12g",v))
            }
            v=num(field(lr,3))*sf
            if(v<=0 || v>=top)die("scaled local radius reaches ONCVPSP output grid rlmax")
            set(lr,3,sprintf("%.12g",v))
        }
        for(l=0;l<=lm;l++) {
            r=nc+3+l; s=lname(l)
            if("ref.energy." s in O)set(r,3,opt("ref.energy." s))
            if("qcut." s in O)set(r,6,opt("qcut." s))
            if("ncon." s in O)set(r,4,opt("ncon." s))
            if("nbas." s in O)set(r,5,opt("nbas." s))
            if("nproj." s in O)set(pr+l,2,opt("nproj." s))
            delta=num(field(r,5))-num(field(r,4))
            if(delta<(num(field(pr+l,2))==2?3:2) || delta>5)die("nbas must be ncon+3..ncon+5 for two projectors, ncon+2..ncon+5 for one")
            if("debl." s in O){if(field(pr+l,2)<2)die("projector energy separation needs two projectors");set(pr+l,3,opt("debl." s))}
        }
        if("lpopt" in O){if(field(lr,1)!=4)die("lpopt requires lloc=4");set(lr,2,opt("lpopt"))}
        if("dvloc0" in O){if(field(lr,1)!=4)die("dvloc0 requires lloc=4");set(lr,4,opt("dvloc0"))}
        if("icmod" in O || "fcfact" in O || "rcfact" in O){
            cr=lr+lm+2
            if(nlcc=="off" && (("icmod" in O && num(opt("icmod"))>0) || "fcfact" in O || "rcfact" in O))die("core-model parameters cannot be combined with nlcc=off")
            if(nlcc=="on" && ("icmod" in O && num(opt("icmod"))==0))die("icmod=0 conflicts with nlcc=on")
            if(("icmod" in O && num(opt("icmod"))==0) && ("fcfact" in O || "rcfact" in O))die("fcfact and rcfact cannot be combined with icmod=0")
            _nc=split(X[P[cr]],_ca); cur_ic=(_nc>=1?num(_ca[1]):0); cur_fc=(_nc>=2?num(_ca[2]):0); cur_rc=(_nc>=3?num(_ca[3]):0)
            new_ic=("icmod" in O?num(opt("icmod")):cur_ic)
            if(!("icmod" in O) && "fcfact" in O && new_ic==0)new_ic=3
            if("rcfact" in O && new_ic!=3)die("rcfact requires icmod=3")
            if(new_ic==0){X[P[cr]]="0 0.0"}
            else {
                new_fc=("fcfact" in O?opt("fcfact"):(cur_fc>0?sprintf("%.12g",cur_fc):"5.0"))
                if(new_ic==3){
                    new_rc=("rcfact" in O?opt("rcfact"):(cur_rc>0?sprintf("%.12g",cur_rc):"1.30"))
                    X[P[cr]]=new_ic " " new_fc " " new_rc
                } else {
                    X[P[cr]]=new_ic " " new_fc
                }
            }
        }
        if("grid.rlmax" in O || "grid.drl" in O){
            gridrow=lr+lm+4
            if("grid.rlmax" in O)set(gridrow,1,opt("grid.rlmax"))
            if("grid.drl" in O)set(gridrow,2,opt("grid.drl"))
            top=num(field(gridrow,1));delta=num(field(gridrow,2))
            if(delta<=0 || top/delta>20000 || top/delta<10)die("output grid needs 10..20000 intervals")
            if(num(field(lr,3))>=top)die("local radius reaches output grid extent")
            for(l=0;l<=lm;l++)if(num(field(nc+3+l,2))>=top)die("matching radius reaches output grid extent")
        }
    } else if(eng=="uspp-ae") {
        uspp_scf()
        for(key in O)used[key]=1
    } else if(eng=="uspp") {
        # rwsubs.f: (2i5,2f10.5), optional (5f10.5), (i5,f10.5), (4f10.5).
        nang=field(5,3)+0
        inner=num(substr(X[P[7]],11,10)); core=num(substr(X[P[7]],21,10))
        ni=int((2*nang-2)/5)+1
        localrow=(inner==0?8+ni:8); rcrow=localrow+1
        if(nang<1 || nang>5 || field(1,2)!=2)die("expected a USPP generation input")
        newinner=("rinner" in O?num(opt("rinner")):inner*sf)
        newcore=(rcore!=""?num(rcore):core*sf)
        ic=num(substr(X[P[7]],6,5)); if(nlcc!="")ic=(nlcc=="on")
        if(rcore!="" && nlcc=="")ic=1
        if(ic && newcore<=0)die("NLCC needs a positive --rcore (rpcor)")
        if(newinner<0 || newinner>=10000 || newcore<0 || newcore>=10000)die("USPP radius exceeds fixed-field range")
        if((inner!=0 || "rinner" in O) && newinner<0.00001)die("rinner is below USPP fixed-field precision")
        if(ic && newcore<0.00001)die("core radius is below USPP fixed-field precision")
        # Switching an L-dependent list to a scalar would change the record
        # count. Keep the existing layout and fill that list instead.
        scalar=(inner==0?0:newinner)
        X[P[7]]=sprintf("%5d%5d%10.5f%10.5f",num(substr(X[P[7]],1,5)),ic,scalar,newcore) substr(X[P[7]],31)
        if(inner==0) {
            for(j=0;j<ni;j++) {
                line="";for(i=1;i<=5 && j*5+i<=2*nang-1;i++){v=("rinner" in O?newinner:num(substr(X[P[8+j]],(i-1)*10+1,10))*sf);if(v<0.00001 || v>=10000)die("angular rinner exceeds USPP fixed-field precision");line=line sprintf("%10.5f",v)}
                X[P[8+j]]=line
            }
        }
        localrc=(rcloc!=""?num(rcloc):num(field(localrow,2))*sf)
        if(localrc<0.00001 || localrc>=10000)die("USPP local radius exceeds fixed-field range")
        X[P[localrow]]=sprintf("%5d%10.5f",field(localrow,1),localrc) substr(X[P[localrow]],16)
        nrc=int((nang-1)/4)+1
        for(j=0;j<nrc;j++) {
            line="";for(i=0;i<4 && j*4+i<nang;i++){l=j*4+i;v=(l in R?R[l]:num(substr(X[P[rcrow+j]],i*10+1,10))*sf);if(v<0.00001 || v>=10000)die("radius exceeds fixed-field precision");line=line sprintf("%10.5f",v);seen[l]=1}
            X[P[rcrow+j]]=line substr(X[P[rcrow+j]],i*10+1)
        }
        uspp_scf()
        if("qtryc" in O){
            nbeta=field(localrow,1)+0
            bstart=rcrow+nrc; ttype2=0
            for(r=bstart;r<bstart+nbeta && r<=NRD;r++)if(num(substr(X[P[r]],21,5))==2 || field(r,4)+0==2)ttype2=1
            llocrow=bstart+nbeta+(ttype2?1:0)
            ifqrow=(llocrow+1<=NRD?llocrow+1:0)
            if(!ifqrow || substr(X[P[ifqrow]],1,20) !~ /[0-9]/){
                ifqrow=0; for(r=1;r<=NRD;r++)if(tolower(X[P[r]]) ~ /ifqopt|qtryc/){ifqrow=r;break}
            }
            if(!ifqrow)die("missing USPP ifqopt,nqf,qtryc record")
            qval=num(opt("qtryc"))
            if(qval<=0 || qval>=10000)die("qtryc must be positive and fit USPP 10-char fixed field")
            line_q=X[P[ifqrow]]
            X[P[ifqrow]]=substr(line_q,1,10) sprintf("%10.5f",qval) substr(line_q,21)
        }
    } else if(eng=="fhi98pp") {
        last=field(1,2)+field(1,3)+2; lm=field(last,1)+0
        if(lm<0 || lm>4 || NRD<last)die("incomplete fhi98PP atom and channel table")
        if(rcore!="")set(1,5,rcore)
        if(nlcc=="off")set(1,5,0)
        if(nlcc=="on" && num(field(1,5))<=0)die("NLCC needs an explicit positive --rcore")
        scheme="";if("scheme" in O){scheme=(opt("scheme")=="tm"?"t":"h");set(last,2,scheme)}
        for(r=num(field(1,2))+2;r<last;r++)if(num(field(r,3))>0 || num(field(r,4))>0)occupied[num(field(r,2))]=1
        for(r=last+1;r<=NRD;r++) {
            l=field(r,1)+0
            energy="ref.energy." lname(l)
            if(l in R){set(r,2,R[l]);seen[l]=1}
            if(scheme!="")set(r,4,scheme)
            if(energy in O){
                if(l in occupied)die("fhi98PP scattering energy requires an unoccupied valence channel")
                set(r,3,opt(energy));eref[l]=1
            }
        }
        for(l=0;l<=lm && l<4;l++){
            energy="ref.energy." lname(l)
            if(l in seen || l in eref || (!(l in R) && !(energy in O)))continue
            if(energy in O && l in occupied)die("fhi98PP scattering energy requires an unoccupied valence channel")
            X[++N]=l " " (l in R?R[l]:0) " " (energy in O?opt(energy):0) " " (scheme!=""?scheme:field(last,2))
            if(l in R)seen[l]=1
        }
    } else if(eng=="opium") {
        atom=0;pseudo=0;kb=0;optinfo=0;tolrow=0;pcc=0;gridrow=0
        for(r=1;r<=NRD;r++) {
            section=tolower(field(r,1))
            if(section=="[atom]")atom=r
            if(section=="[pseudo]")pseudo=r
            if(section=="[kbdesign]")kb=r
            if(section=="[optinfo]")optinfo=r
            if(section=="[tol]")tolrow=r
            if(section=="[pcc]")pcc=r
            if(section=="[grid]")gridrow=r
        }
        if(!pseudo || !atom)die("missing Atom/Pseudo section")
        if(nlcc!="" || rcore!="" || "pcc.method" in O){
            if(nlcc=="off" && (rcore!="" || "pcc.method" in O))die("opium core-correction parameters cannot be combined with nlcc=off")
            cur_rp=(pcc?num(field(pcc+1,1)):0.0)
            cur_pm=(pcc && split(X[P[pcc+2]],_pa)>=1?_pa[1]:"lfc")
            if(nlcc=="off"){
                if(pcc){set(pcc+1,1,"0.0")}
            } else {
                new_rp=(rcore!=""?num(rcore):(cur_rp>1e-6?cur_rp:0.8))
                new_pm=("pcc.method" in O?opt("pcc.method"):cur_pm)
                if(new_rp<=0)die("opium NLCC requires positive rcore (rpcc)")
                if(pcc){
                    set(pcc+1,1,sprintf("%.12g",new_rp))
                    set(pcc+2,1,new_pm)
                } else {
                    X[++N]=""; X[++N]="[Pcc]"; X[++N]=sprintf("%.12g",new_rp); X[++N]=new_pm
                }
            }
        }
        if("grid.ngrid" in O){
            ng=opt("grid.ngrid")
            if(gridrow){set(gridrow+1,1,ng)}
            else {X[++N]=""; X[++N]="[Grid]"; X[++N]=ng " 0.0001 0.013"}
        }
        if("tol.energy" in O || "tol.potential" in O){
            te=(tolrow?field(tolrow+1,1):1e-8)
            tv=(tolrow?field(tolrow+1,2):1e-6)
            if(tolrow && (num(te)<=0 || num(tv)<=0))die("incomplete OPIUM Tol section")
            if("tol.energy" in O)te=opt("tol.energy")
            if("tol.potential" in O)tv=opt("tol.potential")
            if(tolrow){set(tolrow+1,1,te);set(tolrow+1,2,tv)}
            else {X[++N]="";X[++N]="[Tol]";X[++N]=te " " tv}
        }
        n=num(field(pseudo+1,1)); total=num(field(atom+2,1))
        # OPIUM dispatches on the first character of its construction token.
        if("method" in O){method=opt("method");set(pseudo+2,1,(method=="rrkj"?"opt":method))}
        for(i=1;i<=n;i++) {
            shell=field(atom+2+total-n+i,1)
            if(shell!~/^[1-9][0-4][0-2]$/)die("unsupported OPIUM orbital label; edit native radii directly")
            l=substr(shell,2,1)+0
            occupied_channel[l]=1
            if(l in R){set(pseudo+1,i+1,R[l]);seen[l]=1}
            s=lname(l); q="opt.qcut." s; nb="opt.nbasis." s
            if(q in O || nb in O){
                if(tolower(field(pseudo+2,1)) !~ /^o/)die("Optinfo tuning requires OPIUM's optimized construction")
                if(!optinfo || num(field(optinfo+i,1))<=0 || num(field(optinfo+i,2))<1)die("missing active OPIUM Optinfo record")
                if(q in O)set(optinfo+i,1,opt(q))
                if(nb in O)set(optinfo+i,2,opt(nb))
            }
        }
        if(lloc!="") {
            if(!(lloc in occupied_channel))die("local channel must be present in the OPIUM valence table")
            if(kb) {
                if(field(kb+1,1) !~ /^[0-3sSpPdDfF]$/)die("incomplete OPIUM KBdesign section")
                set(kb+1,1,lloc)
            } else {
                X[++N]=""
                X[++N]="[KBdesign]"
                X[++N]=lloc
                X[++N]="0"
            }
        }
    } else if(eng=="ape") {
        inside=0
        for(i=1;i<=N;i++) {
            if(X[i]~/^[ \t]*%PPComponents/){inside=1;continue}
            if(inside && X[i]~/^[ \t]*%/){inside=0;continue}
            if(inside && index(X[i],"|")) {
                k=split(X[i],a,"|");l=num(a[2]);if(l in R){a[3]=" " R[l] " ";seen[l]=1}
                if("scheme" in O){if(k!=4)die("scheme change needs a single-projector four-column component");a[4]=" " opt("scheme")}
                line=a[1];for(j=2;j<=k;j++)line=line "|" a[j];X[i]=line
            }
        }
        if(lloc!="")kw("LLocal",lloc,1)
        if(nlcc!="")kw("CoreCorrection",(nlcc=="on"?2:0),1)
        if(rcore!=""){if(nlcc=="off")die("rcore with NLCC off");kw("CoreCorrection",2,1);kw("CoreCorrectionCutoff",rcore,1)}
        for(key in O)if(key!="scheme")kw(key,opt(key),1)
        mix_scheme="broyden"; deriv_method="cubic_spline"
        for(i=1;i<=N;i++){
            n=index(X[i],"="); if(!n)continue
            lk=tolower(trim(substr(X[i],1,n-1))); rv=tolower(trim(substr(X[i],n+1)))
            if(lk=="mixingscheme")mix_scheme=rv
            if(lk=="meshderivmethod")deriv_method=rv
        }
        if("MixingSteps" in O && mix_scheme!="broyden")die("MixingSteps requires MixingScheme=broyden")
        if("MeshFiniteDiffOrder" in O && deriv_method!="finite_diff")die("MeshFiniteDiffOrder requires MeshDerivMethod=finite_diff")
    } else if(eng=="adpack") {
        inside=0;have=0
        for(i=1;i<=N;i++) {
            split(X[i],a)
            if(a[1]=="<pseudo.NandL"){inside=1;continue}
            if(a[1]=="pseudo.NandL>"){inside=0;continue}
            if(inside && a[1]~/^[0-9]+$/){l=a[3]+0;v=(l in R?R[l]:num(a[4])*sf);X[i]=a[1] " " a[2] " " a[3] " " v " " a[5];seen[l]=1;have++}
        }
        if(!have)die("missing pseudo.NandL channels")
        if(rcloc!="")kw("local.cutoff",rcloc,0)
        else if(scale!="") {
            for(i=1;i<=N;i++){split(X[i],a);if(a[1]=="local.cutoff")kw("local.cutoff",num(a[2])*sf,0)}
        }
        if(nlcc!="")kw("charge.pcc.calc",nlcc,0)
        if("pcc.ratio" in O || "pcc.ratio.origin" in O) {
            enabled=0;for(i=1;i<=N;i++){split(X[i],a);if(a[1]=="charge.pcc.calc" && tolower(a[2])=="on")enabled=1}
            if(!enabled)die("partial-core ratios need --nlcc on or an enabled native charge.pcc.calc")
        }
        if(beta!="")kw("scf.Init.Mixing.Weight",beta,0)
        if(tr2!="")kw("scf.criterion",tr2,0)
        for(key in O)kw(key,opt(key),0)
        if("scf.Min.Mixing.Weight" in O || "scf.Max.Mixing.Weight" in O || beta!=""){
            w_min=0.001; w_init=0.3; w_max=0.8
            for(i=1;i<=N;i++){
                split(X[i],a)
                if(tolower(a[1])=="scf.min.mixing.weight")w_min=num(a[2])
                if(tolower(a[1])=="scf.init.mixing.weight")w_init=num(a[2])
                if(tolower(a[1])=="scf.max.mixing.weight")w_max=num(a[2])
            }
            if(w_min<=0 || w_max>1 || w_min>w_max || w_min>w_init || w_init>w_max)die("ADPACK mixing weights must satisfy 0 < min <= init <= max <= 1")
        }
        if("local.part.vps" in O || "local.origin.ratio" in O){
            local_mode="simple";nvps=0
            for(i=1;i<=N;i++){
                split(X[i],a)
                if(tolower(a[1])=="local.type")local_mode=tolower(a[2])
                if(tolower(a[1])=="number.vps")nvps=num(a[2])
            }
            if("local.part.vps" in O && (local_mode!="simple" || num(O["local.part.vps"])>=nvps))die("local.part.vps needs a valid zero-based channel in simple mode")
            if("local.origin.ratio" in O && local_mode!="polynomial")die("local.origin.ratio requires polynomial local potential")
        }
    } else if(eng=="atompaw") {
        if("paw.semicore_s" in O)opt("paw.semicore_s")
        if("paw.semicore_p" in O)opt("paw.semicore_p")
        split(X[P[3]],maxn);mark=0;for(l=0;l<6;l++)if(maxn[l+1]>l)mark+=maxn[l+1]-l
        r=4;while(r<=NRD && !(field(r,1)==0 && field(r,2)==0 && field(r,3)==0)){vcount[field(r,2)+0]++;r++}
        r+=mark+1;lm=field(r,1)+0;paw=r+1
        if(lm<0 || lm>4 || field(paw,1)+0<=0)die("unsupported AtomPAW orbital/marker layout; edit native input directly")
        split(X[P[paw]],a);line="";nradii=(num(a[2])>0?4:1)
        if("paw.rc" in O || "paw.rc_shape" in O || "paw.rc_vloc" in O || "paw.rc_core" in O){
            radius=(("paw.rc" in O)?num(opt("paw.rc")):num(a[1])*sf)
            shape=("paw.rc_shape" in O?opt("paw.rc_shape"):(nradii==4?num(a[2])*sf:radius))
            localrad=("paw.rc_vloc" in O?opt("paw.rc_vloc"):(nradii==4?num(a[3])*sf:radius))
            corerad=("paw.rc_core" in O?opt("paw.rc_core"):(nradii==4?num(a[4])*sf:radius))
            line=radius " " shape " " localrad " " corerad
            if(nradii==4 && a[5]!="" && a[5]!~/^[!#]/)line=line " " a[5]
        } else {
            for(i=1;i<=nradii;i++)line=line (i==1?"":" ") num(a[i])*sf
            if(nradii==4 && a[5]!="" && a[5]!~/^[!#]/)line=line " " a[5]
        }
        X[P[paw]]=line;radius=num(field(paw,1));r=paw+1
        for(l=0;l<=lm;l++) {
            count[l]=vcount[l];while(tolower(field(r,1))=="y") {count[l]++;r++;if("paw.projector_energy" in O)set(r,1,opt("paw.projector_energy"));r++}
            if(tolower(field(r,1))!="n")die("unsupported AtomPAW projector layout");r++
        }
        if(toupper(field(r,1))!="VANDERBILT")die("typed radii currently require AtomPAW VANDERBILT layout; edit the native input for other methods")
        if("paw.shape" in O)set(r,2,opt("paw.shape"))
        if("paw.local_channel" in O)set(r+1,1,opt("paw.local_channel"))
        if("paw.local_energy" in O){
            if(field(r+1,1)!~/^[0-9]+$/)die("typed local energy needs an angular-momentum/energy local record")
            set(r+1,2,opt("paw.local_energy"))
        }
        r+=2
        for(l=0;l<=lm;l++)for(i=0;i<count[l];i++) {
            v=(l in R?R[l]:num(field(r,1))*sf)
            if(v<=0 || v>radius+1e-10)die("projector radius must be positive and <= PAW radius; increase --rcut-scale first")
            set(r,1,v);seen[l]=1;r++
        }
    } else if(eng=="gth") {
        if(kind=="atom.dat") {
            if("atom.rmax" in O)set(4,1,opt("atom.rmax"))
            if("atom.aa" in O)set(4,2,opt("atom.aa"))
            if("atom.bb" in O)set(4,3,opt("atom.bb"))
            if("atom.rcov" in O)set(5,1,opt("atom.rcov"))
            if("atom.rprb" in O)set(5,2,opt("atom.rprb"))
        } else if(kind=="psp.par") {
            lm=field(6,1)+0
            if("atom.rcov" in O)set(2,1,opt("atom.rcov"))
            if("atom.rprb" in O)set(2,2,opt("atom.rprb"))
            set(5,3,(rcloc!=""?num(rcloc):num(field(5,3))*sf))
            l=0;for(r=7;r<=NRD;r++)if(index(X[P[r]],"so=+0.5")){if(l<=lm){set(r,1,(l in R?R[l]:num(field(r,1))*sf));seen[l]=1}l++}
            for(key in O)if(key~/^atom\.|^fit\./)used[key]=1
        } else if(kind=="FITPAR") {
            lm=field(3,1)+0
            if(rcloc!="" || scale!="")set(2,1,"f")
            if("fit.rloc_free" in O)set(2,1,(opt("fit.rloc_free")==1?"t":"f"))
            for(l=0;l<=lm;l++) {
                if(l in R || scale!="")set(l+4,1,"f")
                if("fit.radius_free" in O)set(l+4,1,(opt("fit.radius_free")==1?"t":"f"))
                seen[l]=1
            }
        } else if(kind=="weights.par") {
            if("fit.penalty_weight" in O){
                if(field(3,1)!~/^[-+0-9.eEdD]+$/)die("missing native GTH penalty weight")
                set(3,1,num(field(3,1))*num(opt("fit.penalty_weight")))
            }
            for(r=1;r<=NRD;r++)if(field(r,1)~/^[0-9]+$/ && field(r,2)~/^[0-9]+$/) {
                if("fit.eigenvalue_weight" in O)set(r,4,num(field(r,4))*num(opt("fit.eigenvalue_weight")))
                if("fit.charge_weight" in O)set(r,5,num(field(r,5))*num(opt("fit.charge_weight")))
            }
        }
        # Options live in separate native files; their owning adapter validates
        # them, and the complete four-file set is committed together.
        for(key in O)used[key]=1
        if(kind!="psp.par" && kind!="FITPAR")for(l in R)seen[l]=1
    }
    if(eng!="oncvpsp" && eng!="oncv-scale")for(l in R)if(!(l in seen))die("requested radius channel " l " is absent")
    for(key in O)if(!(key in used))die("native control " key " has no applicable record")
    for(i=1;i<=N;i++)print X[i]
}
