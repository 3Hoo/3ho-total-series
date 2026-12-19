VERTEX = """
#version 330
uniform mat4 camera;
in vec3 position;
in vec3 normal;
in vec2 attr_uv_base_color;
in vec2 attr_uv_normal;
in vec2 attr_uv_orm;
in vec2 attr_uv_face_sdf;
in vec2 attr_uv_ilm;
in vec2 attr_uv_ao;
in vec2 attr_uv_emissive;
in vec2 attr_uv_alpha_mask;
out vec3 point;
out vec3 smoothNormal;
out vec2 uv_base_color;
out vec2 uv_normal;
out vec2 uv_orm;
out vec2 uv_face_sdf;
out vec2 uv_ilm;
out vec2 uv_ao;
out vec2 uv_emissive;
out vec2 uv_alpha_mask;
void main() {
    point = position;
    smoothNormal = normal;
    uv_base_color = attr_uv_base_color;
    uv_normal = attr_uv_normal;
    uv_orm = attr_uv_orm;
    uv_face_sdf = attr_uv_face_sdf;
    uv_ilm = attr_uv_ilm;
    uv_ao = attr_uv_ao;
    uv_emissive = attr_uv_emissive;
    uv_alpha_mask = attr_uv_alpha_mask;
    gl_Position = camera * vec4(point, 1.0);
}
"""

FRAGMENT = """
#version 330
in vec3 point;
in vec3 smoothNormal;
in vec2 uv_base_color;
in vec2 uv_normal;
in vec2 uv_orm;
in vec2 uv_face_sdf;
in vec2 uv_ilm;
in vec2 uv_ao;
in vec2 uv_emissive;
in vec2 uv_alpha_mask;
out vec4 pixel;
uniform vec3 eye;
uniform float azimuth;
uniform int mode;
uniform float cutoff;
uniform float strength;
uniform vec3 tint;
uniform float roughnessBias;
uniform float green;
uniform sampler2D base_color;
uniform sampler2D normalMap;
uniform sampler2D orm;
uniform sampler2D face_sdf;
uniform sampler2D ilm;
uniform sampler2D ao;
uniform sampler2D studio;
uniform sampler2D emissive;
uniform sampler2D alpha_mask;
uniform vec4 baseFactor;
uniform vec3 emissiveFactor;
uniform float roughnessFactor;
uniform float metallicFactor;
uniform float aoStrength;
uniform bool packedAO;
const float pi = 3.14159265;

vec3 toSrgb(vec3 c) {
    c = clamp(c, 0.0, 1.0);
    return mix(12.92*c, 1.055*pow(c, vec3(1.0/2.4))-0.055, step(vec3(0.0031308),c));
}

vec3 mappedNormal(vec3 n) {
    vec3 dx = dFdx(point), dy = dFdy(point);
    vec2 u = dFdx(uv_normal), v = dFdy(uv_normal);
    float det = u.x*v.y-u.y*v.x;
    vec3 tangent = (dx*v.y-dy*u.y)*sign(det);
    tangent -= n * dot(tangent,n);
    if (dot(tangent,tangent)<1e-28) return n;
    tangent = normalize(tangent);
    // Blender exports v_gltf = 1 - v_bake; positive green follows the bake bitangent.
    vec3 b = -cross(n, tangent) * sign(det * dot(n, cross(dx,dy)));
    vec3 sampleN = texture(normalMap, uv_normal).xyz * 2.0 - 1.0;
    sampleN.xy *= vec2(strength, strength*green);
    return normalize(mat3(tangent,b,n) * sampleN);
}

vec3 environment(vec3 dir, float level) {
    vec2 coord = vec2(atan(dir.y,dir.x)/(2.0*pi)+0.5, acos(clamp(dir.z,-1.0,1.0))/pi);
    return textureLod(studio,coord,level).rgb;
}

vec3 pbr(vec3 albedo, vec3 n, vec3 l, vec3 v) {
    vec3 packedMap = texture(orm,uv_orm).rgb;
    float rough = clamp(packedMap.g * roughnessFactor + roughnessBias,0.07,1.0);
    float metal = packedMap.b * metallicFactor;
    float occlusion = mix(1.0, packedAO ? packedMap.r : texture(ao,uv_ao).r, aoStrength);
    vec3 h = normalize(l+v);
    float nl = max(dot(n,l),0.0), nv = max(dot(n,v),0.001);
    float nh = max(dot(n,h),0.0), vh = max(dot(v,h),0.0);
    vec3 f0 = mix(vec3(0.04),albedo,metal);
    vec3 f = f0+(1.0-f0)*pow(1.0-vh,5.0);
    float a2 = pow(rough,4.0);
    float d = a2 / (pi*pow(nh*nh*(a2-1.0)+1.0,2.0));
    float k = pow(rough+1.0,2.0)/8.0;
    float vis = 0.25 / (mix(nv,1.0,k)*mix(nl,1.0,k));
    vec3 diffuse = albedo*(1.0-metal);
    vec3 sun = ((1.0-f)*diffuse/pi + d*vis*f)*nl*vec3(3.7,3.45,3.2);
    vec3 reflected = environment(reflect(-v,n), rough*6.0);
    vec3 fresnel = f0 + (max(vec3(1.0-rough),f0)-f0)*pow(1.0-nv,5.0);
    vec3 ambient = diffuse*environment(n,5.5)*0.44 + reflected*fresnel;
    vec3 c = sun + occlusion*ambient;
    return c*(2.51*c+0.03)/(c*(2.43*c+0.59)+0.14);
}

void main() {
    vec4 base = texture(base_color,uv_base_color) * baseFactor;
    vec3 n = normalize(smoothNormal);
    vec3 view = normalize(eye-point);
    float a = radians(azimuth);
    vec3 light = normalize(vec3(sin(a),-cos(a),0.54));
    if (mode == 0 || mode == 1) n = mappedNormal(n);
    if (!gl_FrontFacing) n = -n;
    if (base.a * texture(alpha_mask,uv_alpha_mask).r < cutoff) discard;
    vec3 c = base.rgb * tint;
    if (mode == 0) {
        c = pbr(c,n,light,view);
    } else if (mode == 1) {
        vec3 mask = texture(ilm,uv_ilm).rgb;
        float shade = 1.0-smoothstep(-0.05,0.06,dot(n,light));
        c *= mix(vec3(1), vec3(0.60,0.54,0.68), shade*mask.r);
        c *= mix(0.62,1.0,texture(ao,uv_ao).r);
        c += 0.09*mask.g*pow(1.0-clamp(dot(view,n),0.0,1.0),3.0);
        c *= 1.0-0.12*mask.b;
    } else if (mode == 2) {
        vec2 sdf = texture(face_sdf,uv_face_sdf).rg;
        float threshold = azimuth >= 0.0 ? sdf.r : sdf.g;
        float shadow = 1.0-smoothstep(-0.025,0.025,threshold-abs(azimuth)/180.0);
        c *= mix(vec3(1),vec3(0.62,0.52,0.64),texture(ilm,uv_ilm).r*shadow);
    }
    c += texture(emissive,uv_emissive).rgb * emissiveFactor;
    pixel = vec4(toSrgb(c),1.0);
}
"""
