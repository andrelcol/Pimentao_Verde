# Conservative Bound Proof (K0 V2.1.1)

## Server region

A successful tackle requires

\[
\left(\frac{|x|}{L}\right)^{e}+\left(\frac{|y|}{W}\right)^{e}<1
\]

with \(e>0\), \(L\in\{\texttt{tackle\_dist},\texttt{tackle\_back\_dist}\}\) by sign of body-relative \(x\), and \(W=\texttt{tackle\_width}\).

## Rectangle enclosure

Each term is nonnegative, so membership implies \(|x|<L\) and \(|y|<W\).  
Hence every reachable ball position in the player body frame lies in the open rectangle \((-L,L)\times(-W,W)\subset[-L,L]\times[-W,W]\).

## Euclidean reach

Any point in that rectangle has Euclidean norm \(<\sqrt{L^{2}+W^{2}}\) (strict for the open set; closed rectangle \(\le\)).

After an arbitrary body rotation, Euclidean distance is invariant, so the same bound holds in field coordinates relative to the opponent.

## Removing sqrt

\[
\sqrt{L^{2}+W^{2}}\le L+W
\]

for \(L,W\ge0\). Therefore

\[
R_{\mathrm{conservative}}=L_{\max}+W,\quad L_{\max}=\max(L_{\mathrm{front}},L_{\mathrm{back}})
\]

is an orientation-independent outer envelope (strictly larger than the rotated AABB diagonal when both are positive).

## Position uncertainty

If the opponent’s true position lies in a disk of radius \(r\) about the perceived position, the minimum possible distance from the ball to some uncertain opponent pose is at least

\[
d_{\min}\ge \max(0,\,d_{\mathrm{perceived}}-r).
\]

Protocol etapa 4 implements this by (i) outward intervals on opponent coordinates of half-width \(r\) (axis-aligned box overapprox of the disk) and (ii) threshold

\[
T=\mathrm{up}(\mathrm{up}(L_{\max}+W)+r+m).
\]

Including \(r\) both in the displacement intervals and in \(T\) is **intentionally double-conservative** relative to a pure \(d_{\mathrm{perceived}}-r>R_{\mathrm{conservative}}+m\) test. Soundness is preserved; exposure may fall. Per etapa 5, \(L/W/m\) are not tightened to recover accepts.

With squared comparison and interval outward rounding (see `NUMERIC_ROUNDING_AUDIT.md`), SAFE only when \(\underline{d^{2}}>\overline{T^{2}}\).

## Body angle

Because the envelope is valid for every orientation, **body angle / bodyCount are not inputs to SAFE_ACCEPT**.

## Conservatism vs V2.1

States outside the true superellipse but inside the \(L+W\) disk may be rejected. That is intended.  
No state inside the conservative envelope may be accepted.
