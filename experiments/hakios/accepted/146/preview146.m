// Exercise the iPadOS GLES -> Metal path without a camera or any app data.
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <OpenGLES/EAGL.h>
#import <OpenGLES/ES2/gl.h>
#import <OpenGLES/ES2/glext.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach/mach_time.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <CommonCrypto/CommonDigest.h>

static double ms(void) {
    static mach_timebase_info_data_t tb;
    if (!tb.denom) mach_timebase_info(&tb);
    return (double)mach_absolute_time() * tb.numer / tb.denom / 1e6;
}

static void require(int good, const char *stage) {
    if (!good) { fprintf(stderr, "FAIL %s gl=%#x\n", stage, glGetError()); exit(2); }
}

static GLuint shader(GLenum kind, const char *source) {
    GLuint s = glCreateShader(kind);
    glShaderSource(s, 1, &source, NULL);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    require(ok, "compile");
    return s;
}

static GLuint pipeline(void) {
    const char *vs = "attribute vec2 p; attribute vec2 uv; varying highp vec2 v;"
                     "void main(){v=uv; gl_Position=vec4(p,0.,1.);}";
    const char *fs = "precision mediump float; varying highp vec2 v;"
                     "uniform sampler2D y; uniform sampler2D uv; uniform mat3 matrix;"
                     "void main(){float a=texture2D(y,v).r-0.0627451;"
                     "vec2 b=texture2D(uv,v).ra-vec2(.5);"
                     "gl_FragColor=vec4(matrix*vec3(a,b),1.);}";
    GLuint prog = glCreateProgram();
    GLuint vert = shader(GL_VERTEX_SHADER, vs), frag = shader(GL_FRAGMENT_SHADER, fs);
    glAttachShader(prog, vert);
    glAttachShader(prog, frag);
    glBindAttribLocation(prog, 0, "p");
    glBindAttribLocation(prog, 1, "uv");
    glLinkProgram(prog);
    GLint ok = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &ok);
    require(ok, "link");
    glDeleteShader(vert);
    glDeleteShader(frag);
    glUseProgram(prog);
    glUniform1i(glGetUniformLocation(prog, "y"), 0);
    glUniform1i(glGetUniformLocation(prog, "uv"), 1);
    GLfloat matrix[] = {1.164,1.164,1.164, 0,-.391,2.018, 1.596,-.813,0};
    glUniformMatrix3fv(glGetUniformLocation(prog,"matrix"), 1, GL_FALSE, matrix);
    return prog;
}

static void texture(GLuint tex, int plane, int w, int h) {
    int rows = h >> plane;
    GLenum fmt = plane ? GL_LUMINANCE_ALPHA : GL_LUMINANCE;
    GLubyte *p = malloc(w * rows);
    require(p != NULL, "input");
    for (int j = 0; j < rows; j++) {
        for (int i = 0; i < w; i++) {
            // Every quadrant differs; check orientation, red/blue and both planes.
            p[j*w+i] = plane ? ((i & 1) ? (i<w/2 ? 175:90) : (j<rows/2 ? 95:150))
                             : ((j<h/2 ? 86:148) + (i*19/w) + (j*11/rows));
        }
    }
    glActiveTexture(GL_TEXTURE0 + plane);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, fmt, w>>plane, rows, 0, fmt, GL_UNSIGNED_BYTE, p);
    free(p);
}

static void check_pixels(int w, int h) {
    size_t size = (size_t)w*h*4;
    uint8_t *rgba = calloc(1, size);
    require(rgba != NULL, "readback allocation");
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    require(!glGetError(), "readback");
    unsigned char hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(rgba, (CC_LONG)size, hash);
    printf("PIXELS ");
    for (int i=0; i<CC_SHA256_DIGEST_LENGTH; i++) printf("%02x",hash[i]);
    for (int i=0; i<4; i++) {
        size_t pos = (size_t)((i&1 ? 3:1)*w/4) + w*((i&2 ? 3:1)*h/4);
        uint8_t *p = &rgba[pos*4];
        printf(" %u,%u,%u,%u",p[0],p[1],p[2],p[3]);
        require(p[3]==255 && p[0]+p[1]+p[2]>0, "opaque color");
    }
    puts("");
    free(rgba);
}

static void bench(EAGLContext *ctx, int w, int h, int samples, int layer, int iw, int ih, int count) {
    GLuint fb[2], rb[2], tx[2];
    glGenFramebuffers(2,fb);
    glGenRenderbuffers(2,rb);
    glGenTextures(2,tx);
    CAEAGLLayer *drawable = nil;
    if (layer) [CATransaction begin];
    printf("CASE %dx%d sc=%d layer=%d input=%dx%d\n",w,h,samples,layer,iw,ih);
    for (int i=0; i<(samples==1 ? 1:2); i++) {
        glBindFramebuffer(GL_FRAMEBUFFER, fb[i]);
        glBindRenderbuffer(GL_RENDERBUFFER, rb[i]);
        if (i) {
            glRenderbufferStorageMultisampleAPPLE(GL_RENDERBUFFER,samples,GL_RGBA8_OES,w,h);
        } else if (layer) {
            drawable = [CAEAGLLayer layer];
            drawable.frame = CGRectMake(0,0,w,h);
            drawable.contentsScale = 1;
            drawable.opaque = YES;
            drawable.drawableProperties = @{kEAGLDrawablePropertyRetainedBacking:@NO,
                                             kEAGLDrawablePropertyColorFormat:kEAGLColorFormatRGBA8};
            require([ctx renderbufferStorage:GL_RENDERBUFFER fromDrawable:drawable], "drawable");
        } else {
            glRenderbufferStorage(GL_RENDERBUFFER,GL_RGBA8_OES,w,h);
        }
        glFramebufferRenderbuffer(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_RENDERBUFFER,rb[i]);
        require(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE,"framebuffer");
    }
    texture(tx[0],0,iw,ih);
    texture(tx[1],1,iw,ih);
    glViewport(0,0,w,h);
    glClearColor(0,0,0,1);
    glFinish();
    require(!glGetError(),"setup");
    for (int i=0; i<count+2; i++) @autoreleasepool {
        glBindFramebuffer(GL_FRAMEBUFFER,fb[samples>1]);
        double start=ms();
        glClear(GL_COLOR_BUFFER_BIT);
        glDrawArrays(GL_TRIANGLES,0,6);
        if (samples>1) {
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER_APPLE,fb[0]);
            glBindFramebuffer(GL_READ_FRAMEBUFFER_APPLE,fb[1]);
            glResolveMultisampleFramebufferAPPLE();
        }
        double submitted=ms();
        glFinish();
        double done=ms();
        require(!glGetError(),"draw/resolve");
        printf("FRAME %d %.4f %.4f\n",i-2,submitted-start,done-start);
        require(done-start<1800,"busy");
    }
    glBindFramebuffer(GL_FRAMEBUFFER,fb[0]);
    check_pixels(w,h);
    if (layer) {
        glBindRenderbuffer(GL_RENDERBUFFER,rb[0]);
        require([ctx presentRenderbuffer:GL_RENDERBUFFER],"present");
    }
    glFinish();
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    glDeleteFramebuffers(2,fb);
    if (layer) {
        glBindRenderbuffer(GL_RENDERBUFFER, rb[0]);
        require([ctx renderbufferStorage:GL_RENDERBUFFER fromDrawable:nil], "detach drawable");
        glBindRenderbuffer(GL_RENDERBUFFER,0);
        drawable = nil;
        [CATransaction commit];
        [CATransaction flush];
    }
    glDeleteRenderbuffers(2,rb);
    glDeleteTextures(2,tx);
    glFinish();
    require(!glGetError(),"cleanup");
}

int main(int argc, char **argv) {
    @autoreleasepool {
        setbuf(stdout,NULL);
        setenv("HAKIOS_METAL_CACHE","",1);
        setenv("HAKIOS_METAL_CACHE_SEED","",1);
        require(argc==3,"driver and mode");
        require(!objc_getClass("HakiosMetalDevice"),"driver preloaded");
        require(dlopen(argv[1],RTLD_NOW|RTLD_LOCAL)!=NULL,"driver");
        EAGLContext *ctx = [[EAGLContext alloc] initWithAPI:kEAGLRenderingAPIOpenGLES2];
        require(ctx && [EAGLContext setCurrentContext:ctx], "ES2");
        const char *image=class_getImageName(objc_getClass("HakiosMetalDevice"));
        struct stat a,b;
        require(image && !stat(image,&a) && !stat(argv[1],&b) && a.st_dev==b.st_dev && a.st_ino==b.st_ino,"driver identity");
        printf("DRIVER %s GL=%s\n",argv[1],glGetString(GL_RENDERER));
        GLuint prog=pipeline();
        static const GLfloat data[]={-1,-1,0,0, 1,-1,1,0, -1,1,0,1, -1,1,0,1, 1,-1,1,0, 1,1,1,1};
        glEnableVertexAttribArray(0);
        glEnableVertexAttribArray(1);
        glVertexAttribPointer(0,2,GL_FLOAT,GL_FALSE,16,data);
        glVertexAttribPointer(1,2,GL_FLOAT,GL_FALSE,16,data+2);
        int n=atoi(argv[2]);
        require(n>=3 && n<=80,"sample count");
        @autoreleasepool { bench(ctx,2844,1599,4,1,1920,1080,n); }
        @autoreleasepool { bench(ctx,2844,1599,4,1,544,960,n); }
        @autoreleasepool { bench(ctx,2844,1599,1,0,1920,1080,n); }
        glUseProgram(0);
        glDeleteProgram(prog);
        glFinish();
        require([EAGLContext setCurrentContext:nil],"clear context");
        ctx = nil;
        [CATransaction flush];
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.12]];
    }
    puts("PASS");
    return 0;
}
